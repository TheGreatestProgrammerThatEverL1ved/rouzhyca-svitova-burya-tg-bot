"""Persisted player-choice inbox and response adapter."""
from __future__ import annotations

from ..campaign_localization import campaign_text

import logging
import re
from copy import deepcopy
from html import escape

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from ..application.resolutions import ResolutionService
from ..config import BotConfig
from ..database import Database
from ..domain.effects import EffectError
from ..domain.ownership import player_controls_country
from ..domain.target_slots import selected_effects, validate_selected_countries
from ..roles import role_ids_from_state
from ..player_presentation import player_effects_html, player_conditions_html, country_label, manual_action_html
from .common import edit_detail_page, resource_emojis, send_html_pages, edit_html_pages, _broadcast_to_all_players
from ..domain.resolutions import has_public_decision_outcome, localized
from .common import get_translator
from .resolution_notifications import notify_resolution
from . import resolution_context
from .target_selectors import keyboard as selector_keyboard, resolve as resolve_selector
from .target_presentation import binding_labels, role_title, guidance, bound_preview


logger = logging.getLogger(__name__)
_ID = re.compile(r"[0-9a-f]{32}\Z")
_OPTION = re.compile(r"[A-Za-z0-9]{1,12}\Z")


def _language(db: Database, actor_id: int) -> str:
    return db.get_player_language(actor_id)


def _is_player_choice(view: dict | None) -> bool:
    return bool(view and view.get("source", {}).get("kind") in {"control_decision", "trigger"}
                and view.get("stage", {}).get("kind") in
                {"choice", "country_approval", "admin_approval"})


def _may_view(db: Database, config: BotConfig, view: dict, actor_id: int) -> bool:
    if view["status"] == "pending" and actor_id in view["eligible_actor_ids"]:
        return True
    if actor_id in {response["actor_id"] for response in view["responses"]}:
        return True
    country = view["source"]["country"]
    state = db.snapshot()
    if player_controls_country(state, actor_id, country):
        return True
    if actor_id in role_ids_from_state("sysadmin", config, state):
        return True
    if any(stage["scope"].get("kind") == "country" and player_controls_country(
            state, actor_id, stage["scope"]["country"])
            for stage in view["stages"][:len(view["responses"])]):
        return True
    return False


def _present_effects(effects: list[dict], view: dict, translate, state, emojis=None) -> str:
    resolved = deepcopy(selected_effects(effects, view["target_slots"],
                                         view["target_bindings"]["countries"]))
    bindings = view["target_bindings"]["countries"]
    for effect in resolved:
        if effect["type"] in {"add_global", "activate_spirit", "deactivate_spirit"}:
            continue
        target = effect["target"]
        if target == "acting":
            effect["target"] = {"fixed": view["source"]["country"]}
        elif isinstance(target, dict) and "binding" in target and target["binding"] in bindings:
            effect["target"] = {"fixed": bindings[target["binding"]]}
    return player_effects_html(resolved, view["source"]["country"], state, translate, emojis, bindings=bindings)


async def show_inbox(query, context, config: BotConfig, db: Database,
                     *, country: str | None = None, page: int = 0,
                     country_token: str | None = None, navigation=None) -> None:
    actor_id = query.from_user.id
    translate = get_translator(context, actor_id)
    if country_token is not None:
        navigation = resolution_context.create(country_token)
    if navigation is not None:
        flow = resolution_context.country_flow(context, query, db, navigation)
        if flow is None:
            await _stale_navigation(query, context)
            return
        country = flow["country"]
    service = ResolutionService(db, config=config)
    views = [view for view in service.list_pending(language=_language(db, actor_id))
             if _is_player_choice(view) and actor_id in view["eligible_actor_ids"]
             and (country is None or view["stage"]["scope"].get("country") == country)]
    views.sort(key=lambda view: (view["available_move"], view["source"]["country"], view["id"]))
    pages = max(1, (len(views) + 7) // 8)
    page = max(0, min(page, pages - 1))
    if navigation is None:
        context.user_data["resolution_inbox_page"] = page
    else:
        navigation = {**navigation, "page": page}
    snapshot = db.snapshot()
    lines = [translate("resolution", "inbox_heading", default="<b>Pending resolutions</b>")]
    if country is not None:
        lines = [translate("resolution", "country_inbox_heading",
                           country=escape(country_label(country, snapshot, translate)),
                           count=len(views)), translate("resolution", "response_rules")]
    rows = []
    for view in views[page * 8:(page + 1) * 8]:
        target_country = view["stage"]["scope"].get("country")
        target = country_label(target_country, snapshot, translate) if target_country else translate("resolution", "sysadmin", default="SysAdmin")
        decision = view["decision"]
        title = campaign_text(view["title"], translate)
        if decision:
            origin = f"#{decision['number']} {campaign_text(decision['name'], translate)}"
            title = origin if view["source"]["kind"] == "control_decision" else f"{origin} · {title}"
        label = f"{country_label(view['source']['country'], snapshot, translate)}: {title} → {target}"
        stage = translate("resolution", "inbox_stage", kind=translate("resolution", view["stage"]["kind"]),
                          current=len(view["responses"]) + 1, total=len(view["stages"]))
        availability = translate("resolution", "action_available" if view["available"] else "action_later",
                                 move=view["available_move"])
        lines.append(f"• {escape(label)}\n{escape(stage)} · {escape(availability)}")
        rows.append([InlineKeyboardButton(text=label[:60], callback_data=f"r:v:{view['id']}")])
    if not views:
        lines.append(translate("resolution", "inbox_empty", default="No pending resolutions for you."))
    if pages > 1:
        page_buttons = []
        if page:
            page_buttons.append(InlineKeyboardButton(
                text=translate("admin_list_navigation", "prev", default="⬅️ Prev"),
                callback_data=f"r:i:{page - 1}"))
        if page + 1 < pages:
            page_buttons.append(InlineKeyboardButton(
                text=translate("admin_list_navigation", "next", default="Next ➡️"),
                callback_data=f"r:i:{page + 1}"))
        rows.append(page_buttons)
    rows.append([InlineKeyboardButton(text=translate("general", "back", default="⬅️ Back"),
                                      callback_data=("r:b" if navigation is not None else
                                          "sysadmin:panel" if actor_id in role_ids_from_state(
                                          "sysadmin", config, snapshot) else "menu:main"))])
    markup = InlineKeyboardMarkup(rows)
    if navigation is not None:
        markup = resolution_context.bind(context, navigation, markup)
    await edit_html_pages(query, context, "\n".join(lines), reply_markup=markup)


async def show_detail(query, context, config: BotConfig, db: Database,
                      resolution_id: str, *, page: int = 0,
                      expected_revision: int | None = None, navigation=None) -> None:
    actor_id = query.from_user.id
    translate = get_translator(context, actor_id)
    if navigation is not None and resolution_context.country_flow(
            context, query, db, navigation) is None:
        await _stale_navigation(query, context)
        return
    snapshot = db.snapshot()
    emojis = resource_emojis(context)
    service = ResolutionService(db, config=config)
    view = service.view(resolution_id, language=_language(db, actor_id))
    if not _is_player_choice(view) or not _may_view(db, config, view, actor_id):
        await query.answer(translate("resolution", "not_available",
                                     default="This choice is unavailable to you."), show_alert=True)
        return
    if expected_revision is not None and view["revision"] != expected_revision:
        await query.answer(translate("resolution", "stale_proposal"), show_alert=True)
        return
    kind = (translate("resolution", "country_approval", default="Country Approval")
            if view["stage"]["kind"] == "country_approval" else
            translate("resolution", "admin_approval", default="Admin Approval")
            if view["stage"]["kind"] == "admin_approval" else
            translate("resolution", "choice", default="Player choice"))
    target = view["stage"]["scope"].get("country", translate("resolution", "sysadmin", default="SysAdmin"))
    stage_number = len(view["responses"]) + (0 if view["status"] == "resolved" else 1)
    stage_line = (translate("resolution", "choice_stage_line",
                            default="{source} · Player choice · stage {current}/{total}",
                            source=escape(country_label(view["source"]["country"], snapshot, translate)),
                            current=stage_number, total=len(view["stages"]))
                  if view["stage"]["kind"] == "choice" else
                  translate("resolution", "stage_line",
                            default="{source} asks {target} · {kind} · stage {current}/{total}",
                            source=escape(country_label(view["source"]["country"], snapshot, translate)), target=escape(country_label(target, snapshot, translate) if view["stage"]["scope"].get("country") else target),
                            kind=escape(kind), current=stage_number, total=len(view["stages"])))
    lines = [f"<b>{escape(campaign_text(view['title'], translate))}</b>", escape(campaign_text(view["description"], translate)), stage_line,
             translate("resolution", "source_consumed",
                       default="The Control Decision was consumed in move {move}. This choice is available from move {available}.",
                       move=service.get(resolution_id)["source"]["move"],
                       available=view["available_move"])]
    manual = manual_action_html(service.get(resolution_id)["source"]["definition"], _language(db, actor_id), translate)
    if manual:
        lines.append(manual)
    if view["target_slots"] and any("target_bindings" in response for response in view["responses"]):
        bound = view["target_bindings"]["countries"]
        lines.append(translate("resolution", "accepted_targets", default="Accepted targets:"))
        labels = binding_labels(view["target_slots"], translate)
        lines.extend(f"• {escape(labels.get(name, name))} [{escape(name)}]: " +
                     escape(country_label(country, snapshot, translate)) for name, country in bound.items())
    rows = []
    for index, response in enumerate(view["responses"][:-1] if view["status"] == "resolved" else view["responses"]):
        previous = view["stages"][index]
        chosen = next(option for option in previous["options"] if option["id"] == response["option_id"])
        lines.append(translate("resolution", "prior_stage", default="Stage {stage}: {option}",
                               stage=index + 1, option=escape(chosen["label"])))
        prior_effects = _present_effects(chosen["effects"], view, translate, snapshot, emojis)
        if prior_effects and view["outcome"] and view["outcome"]["status"] == "failure":
            lines.append(translate("resolution", "discarded_effects",
                                   default="Earlier successful-path effects were not applied."))
        elif prior_effects:
            lines.append(prior_effects)
    if view["status"] == "pending" and view["responses"]:
        lines.append(translate("resolution", "held_effects",
                               default="Earlier stage effects are held for final success. Decline discards them."))
    if view["status"] == "pending":
        lines.append(translate("resolution", "response_rules"))
        if not view["available"]:
            lines.append(translate("resolution", "not_yet_available",
                                   default="Wait until the available move."))
        slots = view["target_slots"] if view["stage"]["kind"] == "choice" else []
        bindings = view["target_bindings"]["countries"]
        if slots:
            for index, slot in enumerate(slots):
                selected = [bindings[name] for name in slot["bindings"] if name in bindings]
                slot_label = role_title(slots, slot, translate)
                selected_labels = [country_label(name, snapshot, translate) for name in selected]
                lines.append(f"{escape(slot_label)} ({slot['min']}–{slot['max']}): " +
                             (", ".join(escape(name) for name in selected_labels) or "—"))
                lines.append(escape(guidance(slot, translate)))
                if view["available"] and actor_id in view["eligible_actor_ids"]:
                    callback = f"r:x:{view['id']}:{index}:{view['revision']}:p:0"
                    if len(callback.encode("utf-8")) <= 64:
                        rows.append([InlineKeyboardButton(
                            text=f"{', '.join(selected_labels) or slot_label}"[:60],
                            callback_data=callback)])
            complete = not validate_selected_countries(
                slots, bindings, view["source"]["country"], db.snapshot().get("countries", {}),
                complete=True)
        else:
            complete = True
        for option in view["stage"]["options"]:
            label = escape(option["label"])
            effects = _present_effects(option["effects"], view, translate, snapshot, emojis)
            lines.append(f"\n<b>{label}</b>" + (f"\n{effects}" if effects else ""))
            preview = bound_preview(option["effects"], view["target_slots"], translate,
                                    bindings=bindings) if view["target_slots"] else ""
            if preview:
                lines.append(preview)
            if option.get("conditions"):
                lines.append(player_conditions_html(option["conditions"], view["source"]["country"],
                                                    snapshot, translate, emojis))
            if option["result"] == "continue" and effects:
                lines.append(translate("resolution", "deferred_effects",
                                       default="These effects apply only if the final stage succeeds."))
            if view["stage"]["kind"] != "choice" and option["id"] == "decline" and not effects:
                lines.append(translate("resolution", "default_failure", default="Decline applies no numeric effects."))
            if view["stage"]["kind"] == "country_approval" and option["id"] == "accept":
                lines.append(translate("resolution", "single_response", default="One current controller response is enough; SysAdmin may respond only with no controllers."))
            if view["stage"]["kind"] == "admin_approval" and option["id"] == "accept":
                lines.append(translate("resolution", "single_sysadmin", default="One SysAdmin response is enough."))
            callback = (f"r:o:{view['id']}:{option['id']}:{view['revision']}" if slots and
                        len(view["stage"]["options"]) > 1 else
                        f"r:p:{view['id']}:{option['id']}:{view['revision']}:"
                        f"{view['stage']['revision']}:{view['stage']['id']}")
            if view["available"] and actor_id in view["eligible_actor_ids"] and (
                    not slots or len(view["stage"]["options"]) > 1 or complete) and len(callback.encode("utf-8")) <= 64:
                rows.append([InlineKeyboardButton(text=option["label"][:60],
                                                  callback_data=callback)])
        if slots and len(view["stage"]["options"]) > 1 and view["proposal_option_id"]:
            option = next(item for item in view["stage"]["options"]
                          if item["id"] == view["proposal_option_id"])
            lines.append(translate("resolution", "proposed_option", default="Proposed: {option}",
                                   option=escape(option["label"])))
            if complete and view["available"] and actor_id in view["eligible_actor_ids"]:
                callback = (f"r:p:{view['id']}:{option['id']}:{view['revision']}:"
                            f"{view['stage']['revision']}:{view['stage']['id']}")
                if len(callback.encode("utf-8")) <= 64:
                    rows.append([InlineKeyboardButton(translate("resolution", "confirm_proposal",
                                                         default="✅ Confirm proposal"), callback_data=callback)])
    else:
        selected_id = view["responses"][-1]["option_id"]
        selected = next(option for option in view["stage"]["options"]
                        if option["id"] == selected_id)
        lines.append(translate("resolution", "outcome_status",
                               default="{status}: {option}",
                               status=escape(translate("resolution", "success", default="Success")
                                   if view["outcome"]["status"] == "success" else
                                   translate("resolution", "failure", default="Failure")),
                               option=escape(selected["label"])))
        applied = view["outcome"]["effects"]
        if applied:
            lines.append(translate("resolution", "effects_applied",
                                   default="Branch effects applied."))
            lines.append(player_effects_html(applied, view["source"]["country"], snapshot,
                                              translate, emojis, outcomes=True))
        else:
            lines.append(translate("resolution", "no_effects", default="No numeric effects."))
    inbox_page = (navigation["page"] if navigation is not None else
                  context.user_data.get("resolution_inbox_page", 0))
    rows.append([InlineKeyboardButton(text=translate("general", "back", default="⬅️ Back"),
                                      callback_data=f"r:i:{inbox_page}" if inbox_page else "r:i")])
    if view["target_slots"] or navigation is not None:
        rows.insert(-1, [InlineKeyboardButton(
            text=translate("admin_help", "button", default="❓ Help"),
            callback_data=f"r:h:{view['id']}")])
    detail_navigation = {**navigation, "detail_page": page} if navigation is not None else None
    await edit_detail_page(query, "\n".join(lines), translate=translate,
        prefix=f"r:d:{view['id']}:{view['revision']}", page=page, heading=campaign_text(view["title"], translate),
        reply_markup=InlineKeyboardMarkup(rows),
        markup_transform=(lambda markup: resolution_context.bind(context, detail_navigation, markup))
            if navigation is not None else None)


async def _stale_navigation(query, context):
    await query.answer(get_translator(context, query.from_user.id)(
        "resolution", "stale_navigation"), show_alert=True)


async def handle_actions(query, parts: list[str], context, config: BotConfig,
                         db: Database, *, navigation=None) -> None:
    translate = get_translator(context, query.from_user.id)
    if len(parts) == 3 and parts[0] == "c":
        resolved = resolution_context.resolve(context, query, db, parts[1], parts[2])
        if resolved is None:
            await _stale_navigation(query, context)
            return
        navigation, callback = resolved
        await handle_actions(query, callback.split(":")[1:], context, config, db,
                             navigation=navigation)
        return
    if parts == ["b"] and navigation is not None:
        flow = resolution_context.country_flow(context, query, db, navigation)
        if flow is None:
            await _stale_navigation(query, context)
            return
        from .country import show_country_view
        await show_country_view(query, context, config, db,
                                country_name=flow["country"], page=flow["page"])
        return
    if parts == ["i"]:
        await show_inbox(query, context, config, db, navigation=navigation)
        return
    if len(parts) == 2 and parts[0] == "i" and parts[1].isdigit():
        await show_inbox(query, context, config, db, page=int(parts[1]), navigation=navigation)
        return
    if len(parts) == 2 and parts[0] == "v" and _ID.fullmatch(parts[1]):
        await show_detail(query, context, config, db, parts[1], navigation=navigation)
        return
    if (len(parts) == 4 and parts[0] == "d" and _ID.fullmatch(parts[1])
            and parts[2].isdigit() and parts[3].isdigit()):
        await show_detail(query, context, config, db, parts[1],
                          expected_revision=int(parts[2]), page=int(parts[3]), navigation=navigation)
        return
    if len(parts) == 2 and parts[0] == "h" and _ID.fullmatch(parts[1]):
        view = ResolutionService(db, config=config).view(parts[1])
        if not _is_player_choice(view) or not _may_view(db, config, view, query.from_user.id):
            await query.answer(translate("resolution", "not_available",
                                         default="This request is unavailable to you."), show_alert=True)
            return
        help_text = translate("resolution", "response_rules")
        if view["target_slots"]:
            help_text += "\n\n" + translate("resolution", "target_help", default=(
            "Choose the required countries in this next-move Resolution, then confirm the whole proposal. "
            "Selections are saved and can be reopened after Back, Help, or restart. "
            "The choice applies only if current targets and resources remain valid when it resolves."))
        back = (f"r:d:{parts[1]}:{view['revision']}:{navigation.get('detail_page', 0)}"
                if navigation is not None else f"r:v:{parts[1]}")
        markup = InlineKeyboardMarkup([[InlineKeyboardButton(
            translate("general", "back", default="⬅️ Back"), callback_data=back)]])
        if navigation is not None:
            markup = resolution_context.bind(context, navigation, markup)
        await query.edit_message_text(help_text, reply_markup=markup)
        return
    if (len(parts) == 4 and parts[0] == "o" and _ID.fullmatch(parts[1])
            and _OPTION.fullmatch(parts[2]) and parts[3].isdigit()):
        result = ResolutionService(db, config=config).edit_proposal(
            resolution_id=parts[1], option_id=parts[2],
            expected_revision=int(parts[3]), actor_user_id=query.from_user.id)
        if result.status == "updated":
            await show_detail(query, context, config, db, parts[1], navigation=navigation)
        else:
            await query.answer(translate("resolution", "stale_proposal",
                                         default="Proposal changed or is unavailable. Reopen it."), show_alert=True)
        return
    if (len(parts) in {6, 7} and parts[0] == "x" and _ID.fullmatch(parts[1])
            and parts[2].isdigit() and parts[3].isdigit() and parts[4] in {"p", "s"}
            and (len(parts) == 6 or parts[4] == "p" and parts[6].isdigit())):
        resolution_id, slot_index, revision = parts[1], int(parts[2]), int(parts[3])
        service = ResolutionService(db, config=config)
        view = service.view(resolution_id)
        if (not _is_player_choice(view) or view["status"] != "pending"
                or view["revision"] != revision or view["stage"]["kind"] != "choice"
                or query.from_user.id not in view["eligible_actor_ids"]
                or not view["available"] or slot_index >= len(view["target_slots"])):
            await query.answer(translate("resolution", "stale_proposal",
                                         default="Proposal changed or is unavailable. Reopen it."), show_alert=True)
            return
        slot = view["target_slots"][slot_index]
        snapshot = db.snapshot()
        countries = snapshot.get("countries", {})
        selected = [view["target_bindings"]["countries"][name] for name in slot["bindings"]
                    if name in view["target_bindings"]["countries"]]
        eligible = sorted(set(key for key in countries if slot["allow_self"]
                              or key != view["source"]["country"]) | set(selected))
        if parts[4] == "s":
            country = resolve_selector(eligible, parts[5])
            if country is None:
                await query.answer(translate("resolution", "stale_target",
                                             default="Country changed. Reopen the selector."), show_alert=True)
                return
            result = service.edit_proposal(
                resolution_id=resolution_id, expected_revision=revision,
                actor_user_id=query.from_user.id,
                slot_binding=slot["bindings"][0], target_country=country)
            if result.status == "updated":
                await show_detail(query, context, config, db, resolution_id, navigation=navigation)
            else:
                await query.answer(translate("resolution", "invalid_target",
                                             default="Proposal changed or target is unavailable."), show_alert=True)
            return
        if not parts[5].isdigit():
            await query.answer(translate("resolution", "invalid_page",
                                         default="Invalid selector page."), show_alert=True)
            return
        markup = selector_keyboard(
            eligible, page=int(parts[5]),
            prefix=f"r:x:{resolution_id}:{slot_index}:{revision}",
            back=f"r:v:{resolution_id}", selected=selected,
            labels={key: (country_label(key, snapshot, translate) if key in countries else
                          translate("resolution", "removed_target", default="{name} (removed)", name=key))
                    for key in eligible})
        labels = binding_labels(view["target_slots"], translate)
        text = "\n".join([role_title(view["target_slots"], slot, translate), guidance(slot, translate),
            *[f"{labels[name]} [{name}]: " + (country_label(view["target_bindings"]["countries"][name], snapshot, translate)
                if name in view["target_bindings"]["countries"] else "—") for name in slot["bindings"]],
            translate("resolution", "select_targets")])
        await edit_detail_page(query, escape(text), translate=translate,
            prefix=f"r:x:{resolution_id}:{slot_index}:{revision}:p:{parts[5]}",
            page=int(parts[6]) if len(parts) == 7 else 0,
            heading=role_title(view["target_slots"], slot, translate), reply_markup=markup,
            markup_transform=(lambda markup: resolution_context.bind(context, navigation, markup))
                if navigation is not None else None)
        return
    if (len(parts) == 6 and parts[0] == "p" and _ID.fullmatch(parts[1])
            and _OPTION.fullmatch(parts[2]) and parts[3].isdigit()
            and parts[4].isdigit() and _OPTION.fullmatch(parts[5])):
        resolution_id, option_id = parts[1:3]
        service = ResolutionService(db, config=config)
        try:
            result = service.respond(resolution_id=resolution_id,
                                     expected_revision=int(parts[3]),
                                     stage_id=parts[5], expected_stage_revision=int(parts[4]),
                                     option_id=option_id, actor_user_id=query.from_user.id)
        except EffectError as exc:
            logger.info("Player choice %s could not apply effects: %s", resolution_id, exc)
            await query.answer(get_translator(context, query.from_user.id)(
                "resolution", "effect_failure",
                default="Choice cannot be applied with current resources. It remains pending."),
                show_alert=True)
            return
        if result.status == "resolved":
            await broadcast_control_decision_outcome(context, db, service.get(resolution_id))
            await show_detail(query, context, config, db, resolution_id, navigation=navigation)
            return
        if result.status == "advanced":
            await notify_resolution(context, config, db, resolution_id)
            await show_detail(query, context, config, db, resolution_id, navigation=navigation)
            return
        if result.status == "prerequisites_unavailable":
            await query.answer(get_translator(context, query.from_user.id)(
                "resolution", "prerequisites_unavailable",
                default="Completion is currently unavailable. The request remains pending; try again later."),
                show_alert=True)
            return
        await query.answer(get_translator(context, query.from_user.id)(
            "resolution", "stale_response",
            default="Choice changed, expired, or is unavailable to you. Reopen your inbox."),
            show_alert=True)
        return
    await query.answer(get_translator(context, query.from_user.id)(
        "resolution", "invalid_callback", default="Invalid choice button."), show_alert=True)


async def broadcast_control_decision_outcome(context, db, record):
    if not record or record["status"] != "resolved":
        return
    if not has_public_decision_outcome(record):
        return
    source = record["source"]
    if source["kind"] == "control_decision":
        number = source["definition"].get("number", "?")
        name = source["title"]
    else:
        origin = source["definition"]["source"]
        number, name = origin["decision_number"], origin["decision_name"]
    snapshot = db.snapshot()
    async def send(player_id):
        translate = get_translator(context, player_id)
        language = db.get_player_language(player_id)
        source = record["source"]
        title = f"#{number} {campaign_text(name, translate) if isinstance(name, str) else localized(name, language)}"
        lines = [translate("campaign_display", "public_outcome", default="Control Decision resolved: {country} · {decision}",
                           country=escape(country_label(source["country"], snapshot, translate)), decision=escape(title))]
        for index, response in enumerate(record["responses"]):
            stage = record["stages"][index]
            option = next(o for o in stage["options"] if o["id"] == response["option_id"])
            responder = (country_label(stage["scope"]["country"], snapshot, translate)
                         if stage["scope"].get("country") else translate("resolution", "sysadmin", default="SysAdmin"))
            lines.append(translate("campaign_display", "public_choice", default="{country}: {option}",
                                   country=escape(responder), option=escape(localized(option["label"], language))))
        lines.append(player_effects_html(record["outcome"]["effects"], source["country"], snapshot, translate,
                                       resource_emojis(context), outcomes=True) or
                     escape(translate("resolution", "no_effects", default="No numeric effects.")))
        await send_html_pages(context, player_id, "\n\n".join(lines))
    await _broadcast_to_all_players(context, db, send, label="Control Decision outcome")

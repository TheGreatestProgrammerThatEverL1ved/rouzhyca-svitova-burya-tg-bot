"""Atomic creation, response, and recovery queries for persisted resolutions."""
from __future__ import annotations

import time
import uuid
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from ..config import BotConfig
from ..database import Database
from ..domain.effects import EffectError, apply_effects
from ..domain.moves import current_move
from ..domain.ownership import player_controls_country
from ..domain.resolutions import ResolutionError, localized, normalize_resolution
from ..domain.resources import BASE_RESOURCES
from ..domain.country_flags import trade_access
from ..domain.decision_approvals import partition_approval_conditions, strict_approval_effects
from ..domain.state_changes import conditions, foreign_conditions_pass, strict_conditions_pass
from ..domain.structured_conditions import ConditionError, EvaluationContext
from ..domain.target_slots import selected_effects, validate_selected_countries, validate_slot_effects
from ..roles import role_ids_from_state


@dataclass(frozen=True)
class ResolutionResult:
    status: str
    resolution: dict[str, Any] | None = None


class _PrerequisitesUnavailable(Exception):
    """Abort the commit before dispatch or persistence on a retryable rejection."""


def _collection(state: Mapping[str, Any]) -> dict[str, Any]:
    records = state.get("resolutions")
    if not isinstance(records, dict):
        raise ResolutionError("resolutions collection must be an object")
    return records


def _controllers(state: Mapping[str, Any], country: str) -> set[int]:
    players = state.get("players", {})
    if not isinstance(players, Mapping):
        return set()
    result: set[int] = set()
    for raw_id in players:
        try:
            actor_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        if player_controls_country(state, actor_id, country):
            result.add(actor_id)
    return result


def _actor_role(state: Mapping[str, Any], record: Mapping[str, Any], actor_id: int,
                config: BotConfig | None) -> str | None:
    if type(actor_id) is not int or actor_id < 1:
        return None
    scope = record["stages"][record["current_stage"]]["scope"]
    sysadmins = role_ids_from_state("sysadmin", config, state)
    if scope["kind"] == "sysadmin":
        return "sysadmin" if actor_id in sysadmins else None
    controllers = _controllers(state, scope["country"])
    if controllers:
        return "controller" if actor_id in controllers else None
    return "sysadmin" if actor_id in sysadmins else None


def _current_option(record: Mapping[str, Any], option_id: str) -> dict[str, Any] | None:
    return next((option for option in record["stages"][record["current_stage"]]["options"]
                 if option["id"] == option_id), None)


def _selected_effects(options: list[Mapping[str, Any]], record: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [effect for option in options for effect in selected_effects(
        option["effects"], record.get("target_slots", []),
        record["target_bindings"]["countries"])]


def _effect_context(record: Mapping[str, Any], move: int) -> EvaluationContext:
    return EvaluationContext(
        acting_country=record["source"]["country"],
        evaluation_move=move,
        source_move=record["source"]["move"],
        source_occurrence_id=record["source"]["use_id"],
        target_bindings=record["target_bindings"]["countries"],
        resource_bindings=record["target_bindings"]["resources"],
    )


def _approval_conditions(record: Mapping[str, Any], state: Mapping[str, Any],
                         context: EvaluationContext) -> tuple[list, dict[str, list], list]:
    definition = record["source"]["definition"]
    if record["source"]["kind"] != "control_decision":
        # Trigger occurrences own their predicates; never reinterpret the
        # associated Decision or its approvals as the Trigger's eligibility.
        return conditions(definition.get("conditions")), {}, []
    approvals = []
    for stage in record["stages"]:
        if stage["kind"] == "choice":
            continue
        options = {option["id"]: option for option in stage["options"]}
        if (set(options) != {"accept", "decline"} or options["decline"]["result"] != "failure"
                or options["accept"]["result"] not in {"continue", "success"}):
            return conditions(definition.get("conditions")), {}, []
        approvals.append({"id": stage["id"], "kind": stage["kind"],
                          **({"country": stage["scope"]["country"]}
                             if stage["kind"] == "country_approval" else {}),
                          "accept_effects": _selected_effects([options["accept"]], record),
                          "decline_effects": _selected_effects([options["decline"]], record)})
    return partition_approval_conditions({**definition, "approval_stages": approvals}, state, context)


def _configuration_issues(
    state: Mapping[str, Any], record: Mapping[str, Any], *,
    selected_options: list[Mapping[str, Any]] | None = None,
    check_current_bundles: bool = False,
) -> list[str]:
    countries = state.get("countries", {})
    if not isinstance(countries, Mapping):
        return ["countries collection is invalid"]
    issues: list[str] = []
    slots = record.get("target_slots", [])
    optional_bindings = {name for slot in slots for name in slot["bindings"][slot["min"]:]}
    if slots:
        if record["target_bindings"]["resources"]:
            issues.append("runtime resource bindings are unsupported")
        try:
            validate_slot_effects(slots, [option["effects"] for stage in record["stages"]
                                          for option in stage["options"]])
        except ValueError as exc:
            issues.append(str(exc))
        issues.extend(validate_selected_countries(slots, record["target_bindings"]["countries"],
                                                  record["source"]["country"], countries,
                                                  complete=selected_options is not None))
    def exact_country(name: str) -> None:
        if name not in countries:
            issues.append(f"missing country target: {name}")
        elif next((key for key in countries if key.casefold() == name.casefold()), None) != name:
            issues.append(f"ambiguous country target: {name}")

    source_country = record["source"]["country"]
    if source_country not in countries:
        issues.append(f"missing source country: {source_country}")
    else:
        exact_country(source_country)
    stages = (record["stages"] if selected_options is None else
              [record["stages"][record["current_stage"]]])
    for stage in stages:
        scope = stage["scope"]
        if scope["kind"] == "country" and scope["country"] not in countries:
            issues.append(f"missing responder country: {scope['country']}")
        elif scope["kind"] == "country":
            exact_country(scope["country"])
    options = (selected_options if selected_options is not None else
               [option for stage in record["stages"] for option in stage["options"]])
    for option in options:
        for effect in option["effects"]:
            if not selected_effects([effect], slots, record["target_bindings"]["countries"]):
                continue
            if effect["type"] == "add_global":
                globals_map = state.get("global_variables", {})
                if (not isinstance(globals_map, Mapping)
                        or effect["name"] not in globals_map
                        or type(globals_map[effect["name"]]) is not int):
                    issues.append(f"invalid global target: {effect['name']}")
                continue
            if effect["type"] in {"activate_spirit", "deactivate_spirit"}:
                from ..domain.spirits import SpiritError, spirit_from_state
                try:
                    spirit_from_state(state, effect["spirit_id"])
                except SpiritError as exc:
                    issues.append(str(exc))
                continue
            target = effect["target"]
            if target == "acting":
                country = source_country
            elif "fixed" in target:
                country = target["fixed"]
                if country not in countries:
                    issues.append(f"missing fixed target: {country}")
            else:
                binding = target["binding"]
                country = record["target_bindings"]["countries"].get(binding)
                if country is None:
                    if (selected_options is not None and binding not in optional_bindings) or not slots:
                        issues.append(f"missing country binding: {binding}")
                elif country not in countries:
                    issues.append(f"missing bound country: {country}")
            if country in countries:
                exact_country(country)
            if effect["type"] == "set_country_flag":
                if country in countries:
                    try:
                        trade_access(countries[country])
                    except ValueError as exc:
                        issues.append(str(exc))
                continue
            resource = effect["resource"]
            if isinstance(resource, str):
                resource_name = resource
            else:
                binding = resource["binding"]
                resource_name = record["target_bindings"]["resources"].get(binding)
                if resource_name is None:
                    issues.append(f"missing resource binding: {binding}")
            if country in countries and resource_name:
                country_record = countries[country]
                if not isinstance(country_record, Mapping):
                    issues.append(f"invalid target country record: {country}")
                elif not isinstance(country_record.get("extra_resources", {}), Mapping):
                    issues.append(f"invalid extra resources: {country}")
                elif (resource_name not in BASE_RESOURCES
                      and resource_name not in country_record.get("extra_resources", {})):
                    issues.append(f"missing target resource: {country}.{resource_name}")
                elif not isinstance(country_record.get("disabled_resources", []), list):
                    issues.append(f"invalid disabled resources: {country}")
                elif resource_name in country_record.get("disabled_resources", []):
                    issues.append(f"disabled target resource: {country}.{resource_name}")
    if selected_options is None:
        for target in record["target_bindings"]["countries"].values():
            if target not in countries:
                issues.append(f"missing bound country: {target}")
            else:
                exact_country(target)
    if check_current_bundles and not issues and record["status"] == "pending" and (
            not slots or not validate_selected_countries(
                slots, record["target_bindings"]["countries"], source_country,
                countries, complete=True)):
        previous = [
            next(option for option in record["stages"][index]["options"]
                 if option["id"] == response["option_id"])
            for index, response in enumerate(record["responses"])
        ]
        for option in record["stages"][record["current_stage"]]["options"]:
            if option["result"] == "continue":
                continue
            path = previous + [option] if option["result"] == "success" else [option]
            try:
                apply_effects(deepcopy(dict(state)), {"effects": _selected_effects(path, record)},
                              _effect_context(record, current_move(state)))
            except EffectError as exc:
                issues.append(f"invalid {option['id']} effect bundle: {exc}")
    return sorted(set(issues))


def create_resolution_in_state(
    state: dict[str, Any], candidate: Mapping[str, Any]
) -> ResolutionResult:
    """Insert an accepted request inside the caller's existing Database.commit."""
    record = normalize_resolution(candidate)
    if record["status"] != "pending" or record["responses"]:
        raise ResolutionError("new resolution must be pending without responses")
    records = _collection(state)
    source = record["source"]
    for existing in records.values():
        if not isinstance(existing, Mapping):
            continue
        old_source = existing.get("source")
        if isinstance(old_source, Mapping) and all(
            old_source.get(key) == source[key] for key in ("kind", "id", "country", "use_id")
        ):
            return ResolutionResult("already_exists", deepcopy(existing))
    if record["id"] in records:
        return ResolutionResult("id_conflict")
    issues = _configuration_issues(state, record)
    if issues:
        raise ResolutionError("; ".join(issues))
    records[record["id"]] = deepcopy(record)
    return ResolutionResult("created", deepcopy(record))


class ResolutionService:
    """Resolve one stage per authorized response; defer branch effects until success."""

    def __init__(
        self, database: Database, *, config: BotConfig | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._database = database
        self._config = config
        self._clock = clock

    def create(
        self, *, source_kind: str, source_id: str, source_country: str,
        source_use_id: str, source_move: int, available_move: int,
        source_definition: Mapping[str, Any], title: str | Mapping[str, str],
        description: str | Mapping[str, str], stages: list[dict[str, Any]],
        target_bindings: Mapping[str, Any] | None = None,
        target_slots: list[dict[str, Any]] | None = None,
        resolution_id: str | None = None,
    ) -> ResolutionResult:
        now = self._clock()
        candidate = normalize_resolution({
            "id": resolution_id or uuid.uuid4().hex,
            "revision": 1,
            "source": {"kind": source_kind, "id": source_id, "country": source_country,
                       "use_id": source_use_id, "move": source_move,
                       "definition": source_definition, "title": title,
                       "description": description},
            "available_move": available_move,
            "stages": stages,
            "current_stage": 0,
            "stage_revision": 1,
            "responses": [],
            "target_bindings": target_bindings or {"countries": {}, "resources": {}},
            **({"target_slots": target_slots, "proposal_option_id": None}
               if target_slots else {}),
            "status": "pending",
            "outcome": None,
            "audit": {"created_at": now, "updated_at": now,
                      "resolved_at": None, "resolved_move": None},
        })
        result: ResolutionResult | None = None

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            result = create_resolution_in_state(state, candidate)

        self._database.commit(mutate)
        assert result is not None
        return result

    def respond(
        self, *, resolution_id: str, expected_revision: int,
        stage_id: str, expected_stage_revision: int,
        option_id: str, actor_user_id: int,
    ) -> ResolutionResult:
        result: ResolutionResult | None = None

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            try:
                raw = _collection(state).get(resolution_id)
            except ResolutionError:
                result = ResolutionResult("invalid_configuration")
                return
            if raw is None:
                result = ResolutionResult("not_found")
                return
            try:
                record = normalize_resolution(raw)
                if record["id"] != resolution_id:
                    raise ResolutionError("resolution key differs from id")
            except (ResolutionError, TypeError, ValueError):
                result = ResolutionResult("invalid_configuration", deepcopy(raw))
                return
            if record["status"] == "resolved":
                result = ResolutionResult("already_resolved", deepcopy(record))
                return
            if record["revision"] != expected_revision:
                result = ResolutionResult("stale_revision", deepcopy(record))
                return
            stage = record["stages"][record["current_stage"]]
            if stage["id"] != stage_id or record["stage_revision"] != expected_stage_revision:
                result = ResolutionResult("stale_stage", deepcopy(record))
                return
            move = current_move(state)
            if move < record["available_move"]:
                result = ResolutionResult("unavailable", deepcopy(record))
                return
            option = _current_option(record, option_id)
            if option is None:
                result = ResolutionResult("invalid_option", deepcopy(record))
                return
            if record.get("target_slots") and stage["kind"] == "choice" and (
                    len(stage["options"]) > 1 and record.get("proposal_option_id") != option_id):
                result = ResolutionResult("stale_proposal", deepcopy(record))
                return
            selected = [option]
            if option["result"] == "success":
                selected = [
                    next(choice for choice in record["stages"][index]["options"]
                         if choice["id"] == previous["option_id"])
                    for index, previous in enumerate(record["responses"])
                ] + selected
            issues = _configuration_issues(state, record, selected_options=selected)
            if issues:
                result = ResolutionResult("invalid_configuration", deepcopy(record))
                return
            actor_role = _actor_role(state, record, actor_user_id, self._config)
            if actor_role is None:
                result = ResolutionResult("invalid_actor" if type(actor_user_id) is not int or actor_user_id < 1
                                          else "unauthorized", deepcopy(record))
                return
            context = _effect_context(record, move)
            selected_stages = ([record["stages"][index] for index in range(len(record["responses"]))]
                               if option["result"] == "success" else []) + [stage]
            selected_parts = [selected_effects(chosen["effects"], record.get("target_slots", []),
                                              record["target_bindings"]["countries"])
                              for chosen in selected]
            ordinary, deferred, retained = [], {}, []
            if (option["result"] != "continue" and any(selected_parts)) or (
                    stage["kind"] == "country_approval" and option_id == "accept" and selected_parts[-1]):
                try:
                    ordinary, deferred, retained = _approval_conditions(record, state, context)
                except ConditionError:
                    result = ResolutionResult("prerequisites_unavailable", deepcopy(record))
                    raise _PrerequisitesUnavailable
            applicable = deferred.get(stage_id, []) if option_id == "accept" else []
            # Only the chosen path establishes eligibility. Recheck earlier
            # choices on terminal success because their effects were held.
            applicable = applicable + [condition for chosen in selected
                                       for condition in chosen.get("conditions", [])]
            contribution_pairs = set()
            effects_bundle = []
            for chosen_stage, chosen, effects in zip(selected_stages, selected, selected_parts):
                prerequisites = deferred.get(chosen_stage["id"], []) if chosen["id"] == "accept" else []
                if prerequisites:
                    effects, pairs = strict_approval_effects(effects, prerequisites, state, context)
                    contribution_pairs.update(pairs)
                    if option["result"] == "success" and chosen_stage["id"] != stage_id:
                        applicable = applicable + [p for p in prerequisites if p not in applicable]
                effects_bundle.extend(effects)
            try:
                eligible = strict_conditions_pass({"conditions": applicable}, state, context)
                if eligible and option["result"] != "continue" and effects_bundle:
                    eligible = (foreign_conditions_pass({"conditions": ordinary}, state, context)
                                and strict_conditions_pass({"conditions": retained}, state, context))
            except ConditionError:
                eligible = False
            if not eligible:
                result = ResolutionResult("prerequisites_unavailable", deepcopy(record))
                raise _PrerequisitesUnavailable
            now = self._clock()
            response = {"stage_id": stage_id, "stage_revision": expected_stage_revision,
                        "option_id": option_id, "actor_id": actor_user_id,
                        "actor_role": actor_role, "move": move, "at": now}
            if record.get("target_slots") and stage["kind"] == "choice":
                response["target_bindings"] = deepcopy(record["target_bindings"])
                record["proposal_option_id"] = None
            if option["result"] == "continue":
                record["responses"].append(response)
                record["current_stage"] += 1
                record["stage_revision"] += 1
                record["revision"] += 1
                record["audit"]["updated_at"] = now
                status = "advanced"
            else:
                try:
                    effects = apply_effects(state, {"effects": effects_bundle}, context,
                                            source_kind="resolution", source_id=f"{resolution_id}:{stage_id}:{option_id}",
                                            cause_id=resolution_id, caps=state.get("resource_caps", {}))
                except EffectError as exc:
                    if str(exc) not in {f"negative resource: {country}.{resource}"
                                        for country, resource in contribution_pairs}:
                        raise
                    result = ResolutionResult("prerequisites_unavailable", deepcopy(record))
                    raise _PrerequisitesUnavailable from exc
                record["responses"].append(response)
                record["status"] = "resolved"
                record["outcome"] = {"status": option["result"], "effects": effects}
                record["revision"] += 1
                record["audit"].update(updated_at=now, resolved_at=now, resolved_move=move)
                status = "resolved"
            _collection(state)[resolution_id] = record
            result = ResolutionResult(status, deepcopy(record))

        try:
            self._database.commit(mutate)
        except _PrerequisitesUnavailable:
            pass
        assert result is not None
        return result

    def edit_proposal(self, *, resolution_id: str, expected_revision: int,
                      actor_user_id: int, option_id: str | None = None,
                      slot_binding: str | None = None,
                      target_country: str | None = None) -> ResolutionResult:
        result: ResolutionResult | None = None

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            raw = _collection(state).get(resolution_id)
            if raw is None:
                result = ResolutionResult("not_found")
                return
            try:
                record = normalize_resolution(raw)
            except (ResolutionError, ValueError, TypeError):
                result = ResolutionResult("invalid_configuration")
                return
            if record["status"] != "pending" or record["revision"] != expected_revision:
                result = ResolutionResult("stale_revision", deepcopy(record))
                return
            stage = record["stages"][record["current_stage"]]
            if not record.get("target_slots") or stage["kind"] != "choice":
                result = ResolutionResult("invalid_proposal", deepcopy(record))
                return
            if current_move(state) < record["available_move"]:
                result = ResolutionResult("unavailable", deepcopy(record))
                return
            if _actor_role(state, record, actor_user_id, self._config) is None:
                result = ResolutionResult("unauthorized", deepcopy(record))
                return
            if option_id is not None:
                if slot_binding is not None or _current_option(record, option_id) is None:
                    result = ResolutionResult("invalid_option", deepcopy(record))
                    return
                record["proposal_option_id"] = option_id
            else:
                slots = record["target_slots"]
                slot = next((item for item in slots if item["bindings"][0] == slot_binding), None)
                countries = state.get("countries", {})
                if slot is None or not isinstance(countries, Mapping):
                    result = ResolutionResult("invalid_target", deepcopy(record))
                    return
                bindings = record["target_bindings"]["countries"]
                names = slot["bindings"]
                selected = [bindings[name] for name in names if name in bindings]
                if target_country not in countries and target_country not in selected:
                    result = ResolutionResult("invalid_target", deepcopy(record))
                    return
                if target_country in selected:
                    selected.remove(target_country)
                elif slot["kind"] == "country":
                    selected = [target_country]
                elif len(selected) < slot["max"]:
                    selected.append(target_country)
                else:
                    result = ResolutionResult("invalid_target", deepcopy(record))
                    return
                for name in names:
                    bindings.pop(name, None)
                bindings.update(dict(zip(names, selected)))
                issues = validate_selected_countries(slots, bindings, record["source"]["country"],
                                                     countries, complete=False)
                if issues:
                    result = ResolutionResult("invalid_target", deepcopy(raw))
                    return
            record["revision"] += 1
            record["audit"]["updated_at"] = self._clock()
            _collection(state)[resolution_id] = record
            result = ResolutionResult("updated", deepcopy(record))

        self._database.commit(mutate)
        assert result is not None
        return result

    def get(self, resolution_id: str) -> dict[str, Any] | None:
        records = self._database.snapshot().get("resolutions", {})
        return deepcopy(records.get(resolution_id)) if isinstance(records, dict) else None

    def view(self, resolution_id: str, *, language: str = "en") -> dict[str, Any] | None:
        return self._view_from_state(self._database.snapshot(), resolution_id, language)

    def _view_from_state(
        self, state: Mapping[str, Any], resolution_id: str, language: str
    ) -> dict[str, Any] | None:
        records = state.get("resolutions", {})
        raw = records.get(resolution_id) if isinstance(records, dict) else None
        if raw is None:
            return None
        try:
            record = normalize_resolution(raw)
            if record["id"] != resolution_id:
                raise ResolutionError("resolution key differs from id")
        except (ResolutionError, TypeError, ValueError):
            return {"id": resolution_id, "status": "invalid_configuration",
                    "issues": ["malformed persisted resolution"]}
        issues = _configuration_issues(state, record, check_current_bundles=True)
        stage = record["stages"][record["current_stage"]]
        scope = stage["scope"]
        if scope["kind"] == "country" and scope["country"] in state.get("countries", {}):
            controllers = _controllers(state, scope["country"])
            eligible = controllers or role_ids_from_state("sysadmin", self._config, state)
            fallback = not controllers
        elif scope["kind"] == "sysadmin":
            eligible = role_ids_from_state("sysadmin", self._config, state)
            fallback = False
        else:
            eligible = set()
            fallback = False
        source = record["source"]
        decision = None
        if source["kind"] == "control_decision":
            name = source["definition"].get("name") or source["title"]
            decision = {"number": source["definition"].get("number", "?"),
                        "name": localized(name, language) if isinstance(name, Mapping) else str(name)}
        elif source["kind"] == "trigger":
            origin = source["definition"].get("source", {})
            if (isinstance(origin, Mapping) and origin.get("kind") == "decision_used"
                    and "decision_number" in origin and "decision_name" in origin):
                decision = {"number": origin["decision_number"],
                            "name": origin["decision_name"]}
        return {
            "id": record["id"], "revision": record["revision"],
            "status": record["status"], "outcome": deepcopy(record["outcome"]),
            "available_move": record["available_move"],
            "available": current_move(state) >= record["available_move"],
            "source": {"kind": record["source"]["kind"], "id": record["source"]["id"],
                       "country": record["source"]["country"], "use_id": record["source"]["use_id"]},
            "target_bindings": deepcopy(record["target_bindings"]),
            "target_slots": deepcopy(record.get("target_slots", [])),
            "proposal_option_id": record.get("proposal_option_id"),
            "responses": deepcopy(record["responses"]),
            "stages": [{"id": item["id"], "kind": item["kind"],
                        "scope": deepcopy(item["scope"]),
                        "options": [{"id": option["id"],
                                     "label": localized(option["label"], language),
                                     "result": option["result"],
                                     **({"conditions": deepcopy(option["conditions"])}
                                        if "conditions" in option else {}),
                                     "effects": deepcopy(option["effects"])}
                                    for option in item["options"]]}
                       for item in record["stages"]],
            "title": localized(record["source"]["title"], language),
            "decision": decision,
            "description": localized(record["source"]["description"], language),
            "stage": {"id": stage["id"], "revision": record["stage_revision"],
                      "kind": stage["kind"], "scope": deepcopy(scope),
                      "options": [{"id": option["id"], "label": localized(option["label"], language),
                                   "result": option["result"],
                                   **({"conditions": deepcopy(option["conditions"])}
                                      if "conditions" in option else {}),
                                   "effects": deepcopy(option["effects"])}
                                  for option in stage["options"]]},
            "eligible_actor_ids": sorted(eligible) if record["status"] == "pending" else [],
            "sysadmin_fallback": fallback if record["status"] == "pending" else False,
            "issues": issues,
        }

    def list_pending(self, *, available_only: bool = False, language: str = "en") -> list[dict[str, Any]]:
        state = self._database.snapshot()
        records = state.get("resolutions", {})
        if not isinstance(records, dict):
            return []
        views: list[dict[str, Any]] = []
        for resolution_id in records:
            view = self._view_from_state(state, resolution_id, language)
            if view and view["status"] == "pending" and (not available_only or view["available"]):
                views.append(view)
        return views

    def diagnose(self) -> list[dict[str, Any]]:
        state = self._database.snapshot()
        records = state.get("resolutions", {})
        if not isinstance(records, dict):
            return [{"id": None, "issues": ["resolutions collection is not an object"]}]
        reports: list[dict[str, Any]] = []
        for resolution_id, raw in records.items():
            try:
                record = normalize_resolution(raw)
                if record["id"] != resolution_id:
                    raise ResolutionError("resolution key differs from id")
            except (ResolutionError, TypeError, ValueError) as exc:
                reports.append({"id": resolution_id, "issues": [str(exc)]})
                continue
            if record["status"] != "pending":
                continue
            issues = _configuration_issues(state, record, check_current_bundles=True)
            stage = record["stages"][record["current_stage"]]
            scope = stage["scope"]
            if scope["kind"] == "country" and scope["country"] in state.get("countries", {}):
                if not _controllers(state, scope["country"]) and not role_ids_from_state("sysadmin", self._config, state):
                    issues.append("no eligible responder: country has no controllers or SysAdmins")
            elif scope["kind"] == "sysadmin" and not role_ids_from_state("sysadmin", self._config, state):
                issues.append("no eligible SysAdmin")
            if issues:
                reports.append({"id": resolution_id, "issues": sorted(set(issues))})
        return reports

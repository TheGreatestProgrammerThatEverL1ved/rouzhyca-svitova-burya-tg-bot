from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Mapping

from ..database import Database
from ..domain.campaign_modifiers import resolve_effective_modifiers
from ..domain.economy import bundle_purchase_error, enforce_caps, purchase_cost
from ..domain.deals import normalize_deal
from ..domain.moves import current_move
from ..domain.ownership import player_controls_country
from ..domain.country_flags import set_country_flag, trade_access
from ..domain.resources import (
    cap_exempt_balance, change_cap_exempt, resource_storage, resource_value,
)
from ..domain.event_facts import append_fact, resource_change


class _RejectedBuildingPurchase(Exception):
    """Abort a read-only rejection before commit effects or persistence."""


@dataclass(frozen=True)
class PurchaseResult:
    status: str
    country: str
    resource: str
    quantity: int
    cost: int
    before: dict[str, int]
    after: dict[str, int]
    remaining: int | None = None
    deal_label: str = ""
    inputs: dict[str, int] | None = None
    outputs: dict[str, int] | None = None
    cap_exempt_outputs: dict[str, int] | None = None


class CountryService:
    def __init__(self, database: Database) -> None:
        self._database = database

    def set_trade_access(self, *, country: str, expected: bool, enabled: bool) -> str:
        if type(expected) is not bool or type(enabled) is not bool:
            raise ValueError("trade access must be boolean")
        result = "missing"

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            record = state.get("countries", {}).get(country)
            if record is None:
                return
            if trade_access(record) != expected:
                result = "stale"
                return
            set_country_flag(record, "can_trade", enabled)
            result = "updated"

        self._database.commit(mutate)
        return result

    def purchase_building(
        self,
        *,
        country: str,
        resource: str,
        base_prices: Mapping[str, Any],
        global_modifiers: Mapping[str, Any],
        modifier_key: str | None,
        quantity: int = 1,
    ) -> PurchaseResult:
        return self._purchase_building(
            country=country, resource=resource, base_prices=base_prices,
            global_modifiers=global_modifiers, modifier_key=modifier_key,
            actor_user_id=None, quantity=quantity,
        )

    def purchase_building_for_player(
        self, *, actor_user_id: int, country: str, resource: str,
        base_prices: Mapping[str, Any], global_modifiers: Mapping[str, Any],
        modifier_key: str | None,
        quantity: int = 1,
    ) -> PurchaseResult:
        return self._purchase_building(
            country=country, resource=resource, base_prices=base_prices,
            global_modifiers=global_modifiers, modifier_key=modifier_key,
            actor_user_id=actor_user_id, quantity=quantity,
        )

    def _purchase_building(
        self, *, country: str, resource: str, base_prices: Mapping[str, Any],
        global_modifiers: Mapping[str, Any], modifier_key: str | None,
        actor_user_id: int | None, quantity: int,
    ) -> PurchaseResult:
        result: PurchaseResult | None = None

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            if actor_user_id is not None and not player_controls_country(
                state, actor_user_id, country
            ):
                result = PurchaseResult("unauthorized", country, resource, quantity, 0, {}, {})
                return
            if type(quantity) is not int or quantity < 1:
                result = PurchaseResult("invalid", country, resource, quantity, 0, {}, {})
                return
            record = state.get("countries", {}).get(country)
            if not record:
                result = PurchaseResult("missing", country, resource, quantity, 0, {}, {})
                return
            if resource in set(record.get("disabled_resources", [])):
                result = PurchaseResult("disabled", country, resource, quantity, 0, {}, {})
                return
            cost = purchase_cost(
                base_prices,
                global_modifiers,
                record.get("modifiers", {}),
                resource,
                modifier_key,
                state=state,
                country=country,
            )
            if cost is None:
                result = PurchaseResult(
                    "unavailable", country, resource, quantity, 0, {}, {}
                )
                return
            cost *= quantity
            effective = resolve_effective_modifiers(state, country, record.get("modifiers", {}))
            money = resource_value(record, "money")
            amount = resource_value(record, resource)
            before = {"money": money, resource: amount}
            if money < cost:
                result = PurchaseResult("insufficient", country, resource, quantity, cost, before, before)
                return
            staged = deepcopy(record)
            staged.setdefault("resources", {})["money"] = money - cost
            resource_storage(staged, resource)[resource] = amount + quantity
            # A purchase validates its output without reconciling unrelated balances.
            enforce_caps(staged, state.get("resource_caps", {}), effective,
                         resources={resource})
            if resource_value(staged, resource) != amount + quantity:
                result = PurchaseResult("capped", country, resource, quantity, cost, before, before)
                return
            record.setdefault("resources", {})["money"] = money - cost
            resource_storage(record, resource)[resource] = amount + quantity
            after = {"money": resource_value(record, "money"),
                     resource: resource_value(record, resource)}
            cause = f"purchase:{country}:{resource}:{current_move(state)}:{state['sequence'].get('event_fact_id', 0) + 1}"
            resource_change(state, source_kind="building_purchase", source_id=cause,
                            cause_id=cause, country=country, resource="money",
                            before=money, requested_delta=-cost, after=after["money"])
            resource_change(state, source_kind="building_purchase", source_id=cause,
                            cause_id=cause, country=country, resource=resource,
                            before=amount, requested_delta=quantity, after=after[resource])
            if resource in {"factories", "military_factories", "shipyards"}:
                append_fact(state, "construction_completed", source_kind="building_purchase",
                            source_id=cause, cause_id=cause, country=country,
                            payload={"resource": resource, "quantity": quantity})
            result = PurchaseResult("success", country, resource, quantity, cost, before, after)

        def checked_mutate(state: dict[str, Any]) -> None:
            mutate(state)
            if result is not None and result.status != "success":
                raise _RejectedBuildingPurchase

        try:
            self._database.commit(checked_mutate)
        except _RejectedBuildingPurchase:
            pass
        assert result is not None
        return result

    def purchase_deal(
        self, *, country: str, deal_id: str, quantity: int, move: int
    ) -> PurchaseResult:
        return self._purchase_deal(
            country=country, deal_id=deal_id, quantity=quantity,
            move=move, actor_user_id=None,
        )

    def purchase_deal_for_player(
        self, *, actor_user_id: int, country: str, deal_id: str,
        quantity: int, expected_revision: int | None = None,
    ) -> PurchaseResult:
        return self._purchase_deal(
            country=country, deal_id=deal_id, quantity=quantity,
            move=0, actor_user_id=actor_user_id,
            expected_revision=expected_revision,
        )

    def _purchase_deal(
        self, *, country: str, deal_id: str, quantity: int, move: int,
        actor_user_id: int | None, expected_revision: int | None = None,
    ) -> PurchaseResult:
        result: PurchaseResult | None = None

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            if actor_user_id is not None and not player_controls_country(
                state, actor_user_id, country
            ):
                result = PurchaseResult("unauthorized", country, "", quantity, 0, {}, {})
                return
            record = state.get("countries", {}).get(country)
            if not record:
                result = PurchaseResult("missing", country, "", quantity, 0, {}, {})
                return
            deal = _find_deal(record.get("deals", []), deal_id)
            if not deal:
                result = PurchaseResult("unavailable", country, "", quantity, 0, {}, {})
                return
            try:
                definition = normalize_deal(deal)
            except ValueError:
                result = PurchaseResult("unavailable", country, "", quantity, 0, {}, {})
                return
            inputs = definition["inputs"]
            outputs = definition["outputs"]
            exempt_outputs = definition.get("cap_exempt_outputs", {})
            maximum = definition["max_per_move"]
            resource = next(iter(outputs)) if len(outputs) == 1 else ""
            if expected_revision is not None and expected_revision != definition["revision"]:
                result = PurchaseResult("stale", country, resource, quantity, 0, {}, {})
                return
            if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
                result = PurchaseResult("invalid", country, resource, quantity, 0, {}, {})
                return
            label = definition["label"]
            cost = inputs.get("money", 0) * quantity
            if (set(inputs) | set(outputs) | set(exempt_outputs)) & set(record.get("disabled_resources", [])):
                result = PurchaseResult("disabled", country, resource, quantity, cost, {}, {})
                return
            touched = set(inputs) | set(outputs)
            before = {key: resource_value(record, key) for key in touched}
            exempt_before = {key: cap_exempt_balance(record, key) for key in exempt_outputs}
            scaled_exempt = {key: value * quantity for key, value in exempt_outputs.items()}
            purchase_move = current_move(state) if actor_user_id is not None else move
            purchases = state.get("deal_purchases", {}).get(country, {}).get(str(purchase_move), {})
            purchased = _integer(purchases.get(deal_id))
            error = bundle_purchase_error(
                quantity=quantity,
                max_per_move=maximum,
                already_purchased=purchased,
                inputs=inputs, balances=before,
            )
            status = {"invalid_quantity": "invalid", "move_limit": "limit", "insufficient_input": "insufficient"}.get(error)
            if status:
                remaining = max(0, maximum - purchased) if maximum > 0 else None
                result = PurchaseResult(status, country, resource, quantity, cost, before, before, remaining, label,
                                        {key: value * quantity for key, value in inputs.items()},
                                        {key: value * quantity for key, value in outputs.items()},
                                        scaled_exempt)
                return
            staged = deepcopy(record)
            for key, amount in inputs.items():
                resource_storage(staged, key)[key] = before[key] - amount * quantity
            for key, amount in outputs.items():
                storage = resource_storage(staged, key)
                storage[key] = resource_value(staged, key) + amount * quantity
            for key, amount in scaled_exempt.items():
                change_cap_exempt(staged, key, amount)
            expected = {key: resource_value(staged, key) for key in outputs}
            prospective_state = {**state, "countries": {**state["countries"], country: staged}}
            effective = resolve_effective_modifiers(
                prospective_state, country, staged.get("modifiers", {})
            )
            enforce_caps(staged, state.get("resource_caps", {}), effective)
            if any(resource_value(staged, key) != value for key, value in expected.items()):
                result = PurchaseResult("capped", country, resource, quantity, cost, before, before,
                                        None, label)
                return
            record.clear()
            record.update(staged)
            state.setdefault("deal_purchases", {}).setdefault(country, {}).setdefault(
                str(purchase_move), {}
            )[deal_id] = purchased + quantity
            after = {key: resource_value(record, key) for key in touched}
            cause = f"deal:{deal_id}:{country}:{purchase_move}:{state['sequence'].get('event_fact_id', 0) + 1}"
            for key in sorted(touched):
                resource_change(state, source_kind="deal_purchase", source_id=cause,
                                cause_id=cause, country=country, resource=key,
                                before=before[key],
                                requested_delta=quantity * (outputs.get(key, 0) - inputs.get(key, 0)),
                                after=after[key])
            for key, amount in sorted(scaled_exempt.items()):
                resource_change(state, source_kind="deal_purchase", source_id=cause,
                                cause_id=cause, country=country, resource=key,
                                before=exempt_before[key], requested_delta=amount,
                                after=cap_exempt_balance(record, key), pool="cap_exempt")
            remaining = max(0, maximum - purchased - quantity) if maximum > 0 else None
            result = PurchaseResult("success", country, resource, quantity, cost, before, after, remaining, label,
                                    {key: value * quantity for key, value in inputs.items()},
                                    {key: value * quantity for key, value in outputs.items()},
                                    scaled_exempt)

        self._database.commit(mutate)
        assert result is not None
        return result


def _find_deal(entries: Any, deal_id: str) -> Mapping[str, Any] | None:
    if not isinstance(entries, list):
        return None
    matches = [
        entry for entry in entries
        if isinstance(entry, Mapping) and isinstance(entry.get("id"), str)
        and entry["id"].strip() == deal_id
    ]
    return matches[0] if len(matches) == 1 else None


def _integer(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from ..database import Database
from ..domain.campaign_modifiers import resolve_effective_modifiers
from ..domain.economy import deal_purchase_error, purchase_cost
from ..domain.moves import current_move
from ..domain.ownership import player_controls_country
from ..domain.country_flags import set_country_flag, trade_access
from ..domain.resources import resource_storage, resource_value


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
    ) -> PurchaseResult:
        return self._purchase_building(
            country=country, resource=resource, base_prices=base_prices,
            global_modifiers=global_modifiers, modifier_key=modifier_key,
            actor_user_id=None,
        )

    def purchase_building_for_player(
        self, *, actor_user_id: int, country: str, resource: str,
        base_prices: Mapping[str, Any], global_modifiers: Mapping[str, Any],
        modifier_key: str | None,
    ) -> PurchaseResult:
        return self._purchase_building(
            country=country, resource=resource, base_prices=base_prices,
            global_modifiers=global_modifiers, modifier_key=modifier_key,
            actor_user_id=actor_user_id,
        )

    def _purchase_building(
        self, *, country: str, resource: str, base_prices: Mapping[str, Any],
        global_modifiers: Mapping[str, Any], modifier_key: str | None,
        actor_user_id: int | None,
    ) -> PurchaseResult:
        result: PurchaseResult | None = None

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            if actor_user_id is not None and not player_controls_country(
                state, actor_user_id, country
            ):
                result = PurchaseResult("unauthorized", country, resource, 1, 0, {}, {})
                return
            record = state.get("countries", {}).get(country)
            if not record:
                result = PurchaseResult("missing", country, resource, 1, 0, {}, {})
                return
            if resource in set(record.get("disabled_resources", [])):
                result = PurchaseResult("disabled", country, resource, 1, 0, {}, {})
                return
            effective = resolve_effective_modifiers(
                state, country, record.get("modifiers", {})
            )
            cost = purchase_cost(
                base_prices,
                global_modifiers,
                effective,
                resource,
                modifier_key,
            )
            if cost is None:
                result = PurchaseResult(
                    "unavailable", country, resource, 1, 0, {}, {}
                )
                return
            money = resource_value(record, "money")
            amount = resource_value(record, resource)
            before = {"money": money, resource: amount}
            if money < cost:
                result = PurchaseResult("insufficient", country, resource, 1, cost, before, before)
                return
            record.setdefault("resources", {})["money"] = money - cost
            resource_storage(record, resource)[resource] = amount + 1
            after = {"money": money - cost, resource: amount + 1}
            result = PurchaseResult("success", country, resource, 1, cost, before, after)

        self._database.commit(mutate)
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
        quantity: int,
    ) -> PurchaseResult:
        return self._purchase_deal(
            country=country, deal_id=deal_id, quantity=quantity,
            move=0, actor_user_id=actor_user_id,
        )

    def _purchase_deal(
        self, *, country: str, deal_id: str, quantity: int, move: int,
        actor_user_id: int | None,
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
            resource = deal.get("resource")
            price = _nonnegative_integer(deal.get("price_per_unit"))
            maximum = _nonnegative_integer(deal.get("max_per_move", 0))
            if (
                not isinstance(resource, str) or not resource
                or resource != resource.strip() or price is None or price == 0
                or maximum is None
            ):
                result = PurchaseResult("unavailable", country, "", quantity, 0, {}, {})
                return
            if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
                result = PurchaseResult("invalid", country, resource, quantity, 0, {}, {})
                return
            label = str(deal.get("label", ""))
            cost = price * quantity
            if resource in set(record.get("disabled_resources", [])):
                result = PurchaseResult("disabled", country, resource, quantity, cost, {}, {})
                return
            money = resource_value(record, "money")
            amount = resource_value(record, resource)
            before = {"money": money, resource: amount}
            purchase_move = current_move(state) if actor_user_id is not None else move
            purchases = state.get("deal_purchases", {}).get(country, {}).get(str(purchase_move), {})
            purchased = _integer(purchases.get(deal_id))
            error = deal_purchase_error(
                quantity=quantity,
                price_per_unit=price,
                max_per_move=maximum,
                already_purchased=purchased,
                money=money,
            )
            status = {"invalid_quantity": "invalid", "move_limit": "limit", "insufficient_money": "insufficient"}.get(error)
            if status:
                remaining = max(0, maximum - purchased) if maximum > 0 else None
                result = PurchaseResult(status, country, resource, quantity, cost, before, before, remaining, label)
                return
            record.setdefault("resources", {})["money"] = money - cost
            new_amount = money - cost + quantity if resource == "money" else amount + quantity
            resource_storage(record, resource)[resource] = new_amount
            state.setdefault("deal_purchases", {}).setdefault(country, {}).setdefault(
                str(purchase_move), {}
            )[deal_id] = purchased + quantity
            after = {"money": new_amount if resource == "money" else money - cost,
                     resource: new_amount}
            remaining = max(0, maximum - purchased - quantity) if maximum > 0 else None
            result = PurchaseResult("success", country, resource, quantity, cost, before, after, remaining, label)

        self._database.commit(mutate)
        assert result is not None
        return result


def _find_deal(entries: Any, deal_id: str) -> Mapping[str, Any] | None:
    if not isinstance(entries, list):
        return None
    matches = [
        entry for entry in entries
        if isinstance(entry, Mapping) and str(entry.get("id", "")) == deal_id
    ]
    return matches[0] if len(matches) == 1 else None


def _nonnegative_integer(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str) and value.strip().isdecimal():
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def _integer(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0

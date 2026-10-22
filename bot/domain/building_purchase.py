"""Read-only construction assessment shared by display and transactional execution."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Mapping

from .campaign_modifiers import resolve_effective_modifiers
from .economy import assess_resource_limits, enforce_caps, purchase_cost
from .pricing import pricing_number
from .resources import resource_storage, resource_value
from .wt_rules import building_base_increment


@dataclass(frozen=True)
class BuildingPurchaseAssessment:
    resource: str
    status: str
    unit_price: int | None = None
    money: int = 0
    current: int = 0
    quantity: int = 1
    base_price: float | Fraction | None = None
    wt_surcharge: int = 0
    ceiling: int | None = None
    headroom: int | None = None

    @property
    def cost(self) -> int:
        return 0 if self.unit_price is None else self.unit_price * self.quantity


def assess_building_purchase(
    state: Mapping[str, Any], country: str, resource: str,
    base_prices: Mapping[str, Any], global_modifiers: Mapping[str, Any],
    modifier_key: str | None, *, quantity: int = 1,
) -> BuildingPurchaseAssessment:
    """Assess one unit by default, without changing or normalizing saved state.

    Ownership remains the caller's responsibility. Rejection order and modifier
    timing match the service: disabled, price, funds, selected output cap. In
    particular, ratio caps see the money deduction, but unrelated caps are never
    reconciled and conditional modifiers are resolved against the saved state.
    """
    if type(quantity) is not int or quantity < 1:
        return BuildingPurchaseAssessment(resource, "invalid", quantity=quantity)
    record = state.get("countries", {}).get(country)
    if not record:
        return BuildingPurchaseAssessment(resource, "missing", quantity=quantity)
    values = dict(resource=resource, quantity=quantity,
                  money=resource_value(record, "money"), current=resource_value(record, resource))
    if resource in set(record.get("disabled_resources", [])):
        return BuildingPurchaseAssessment(status="disabled", **values)
    price = purchase_cost(base_prices, global_modifiers, record.get("modifiers", {}),
                          resource, modifier_key, state=state, country=country)
    if price is None:
        return BuildingPurchaseAssessment(status="unavailable", **values)
    values.update(unit_price=price, base_price=pricing_number(base_prices[resource]),
                  wt_surcharge=building_base_increment(state, resource))
    effective = resolve_effective_modifiers(state, country, record.get("modifiers", {}))
    if values["money"] < price * quantity:
        return BuildingPurchaseAssessment(status="insufficient", **values)
    staged = deepcopy(record)
    staged.setdefault("resources", {})["money"] = values["money"] - price * quantity
    resource_storage(staged, resource)[resource] = values["current"] + quantity
    caps = state.get("resource_caps", {})
    limits = assess_resource_limits(staged, caps, effective, resources={resource})
    if limits:
        ceiling = limits[0].ceiling
        values.update(ceiling=ceiling,
                      headroom=None if ceiling is None else max(0, ceiling - values["current"]))
    enforce_caps(staged, caps, effective, resources={resource})
    status = "available" if resource_value(staged, resource) == values["current"] + quantity else "capped"
    return BuildingPurchaseAssessment(status=status, **values)

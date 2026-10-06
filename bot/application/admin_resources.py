"""Transactional Admin resource adjustments.

``gameplay=False`` is for deliberate save repair/import. Such operations change
balances without minting gameplay facts; imported histories begin at the event
coverage cutover recorded by the database normalizer or recovery operation.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Callable, Mapping
from uuid import uuid4

from ..database import Database
from ..domain.campaign_modifiers import resolve_all_effective_modifiers, resolve_effective_modifiers
from ..domain.event_facts import mark_recovery_cutover, resource_change
from ..domain.resources import (
    MILITARY_RESOURCES, INFRASTRUCTURE_RESOURCES, apply_resource_change, cap_exempt_balance,
    change_cap_exempt, total_military_strength,
)
from ..resource_filters import resource_storage_for_country
from ..utils import build_country, enforce_caps


class AdminResourceService:
    def __init__(self, database: Database) -> None:
        self._database = database

    def adjust_single(self, *, country: str, resource: str, delta: int,
                      pool: str = "regular", set_amount: int | None = None,
                      caps: Mapping[str, Any] | None = None,
                      actor_id: int | None = None, gameplay: bool = True) -> dict[str, tuple[int, int]]:
        changes: dict[str, tuple[int, int]] = {}
        operation_id = f"admin:{actor_id}:{uuid4().hex}"

        def mutate(state: dict[str, Any]) -> None:
            record = state.get("countries", {}).get(country)
            if not record:
                return
            if pool == "cap_exempt":
                before = cap_exempt_balance(record, resource)
                change_cap_exempt(record, resource,
                                  set_amount if set_amount is not None else delta,
                                  set_value=set_amount is not None)
            elif resource in MILITARY_RESOURCES:
                before = total_military_strength(record, resource)
                apply_resource_change(record, resource, delta)
            else:
                values = resource_storage_for_country(record, resource)
                try:
                    before = int(values.get(resource, 0))
                except (TypeError, ValueError):
                    before = 0
                values[resource] = before + delta
                if resource in INFRASTRUCTURE_RESOURCES:
                    values[resource] = max(0, values[resource])
            if caps or record.get("resource_caps"):
                payload = dict(record)
                payload.setdefault("name", country)
                country_obj = build_country(payload)
                enforce_caps(country_obj, caps or state.get("resource_caps", {}),
                             resolve_effective_modifiers(state, country))
                record.setdefault("resources", {}).update(country_obj.resources)
            if pool == "cap_exempt":
                after = cap_exempt_balance(record, resource)
            elif resource in MILITARY_RESOURCES:
                after = total_military_strength(record, resource)
            else:
                try:
                    after = int(values.get(resource, 0))
                except (TypeError, ValueError):
                    after = before + delta
            changes[country] = (before, after)
            if gameplay:
                resource_change(state, source_kind="admin_resource", source_id=operation_id,
                                cause_id=operation_id, country=country, resource=resource,
                                before=before,
                                requested_delta=(set_amount - before if set_amount is not None else delta),
                                after=after,
                                pool=("cap_exempt" if pool == "cap_exempt" else "aggregate"
                                      if resource in MILITARY_RESOURCES else "regular"))
            elif before != after:
                mark_recovery_cutover(state)

        self._database.commit(mutate)
        return changes

    def adjust_many(self, *, resource: str, delta: int | None,
                    expression_deltas: Mapping[str, int] | None = None,
                    skip_disabled: bool = True,
                    eligible: Callable[[str, Mapping[str, Any]], bool] | None = None,
                    caps: Mapping[str, Any] | None = None,
                    actor_id: int | None = None, gameplay: bool = True,
                    count_countries: bool = True) -> tuple[dict[str, tuple[int, int]], int, int]:
        changes: dict[str, tuple[int, int]] = {}
        applied = total_countries = 0
        operation_id = f"admin:{actor_id}:{uuid4().hex}"

        def mutate(state: dict[str, Any]) -> None:
            nonlocal applied, total_countries
            adjusted: list[str] = []
            before_values: dict[str, int] = {}
            intended: dict[str, int] = {}
            for country_name, record in state.get("countries", {}).items():
                if count_countries:
                    total_countries += 1
                if skip_disabled and resource in set(record.get("disabled_resources", [])):
                    continue
                if eligible is not None and not eligible(country_name, record):
                    continue
                country_delta = (expression_deltas.get(country_name)
                                 if expression_deltas is not None else delta)
                if not country_delta:
                    continue
                if resource in MILITARY_RESOURCES:
                    before = total_military_strength(record, resource)
                    apply_resource_change(record, resource, country_delta)
                else:
                    values = record.setdefault("resources", {})
                    try:
                        before = int(values.get(resource, 0))
                    except (TypeError, ValueError):
                        before = 0
                    values[resource] = before + country_delta
                    if resource in INFRASTRUCTURE_RESOURCES:
                        values[resource] = max(0, values[resource])
                before_values[country_name] = before
                intended[country_name] = country_delta
                adjusted.append(country_name)
                applied += 1
            if caps or any(state["countries"][name].get("resource_caps") for name in adjusted):
                effective = resolve_all_effective_modifiers(state)
                for country_name in adjusted:
                    record = state["countries"][country_name]
                    if not caps and not record.get("resource_caps"):
                        continue
                    payload = dict(record)
                    payload.setdefault("name", country_name)
                    country_obj = build_country(payload)
                    enforce_caps(country_obj, caps or state.get("resource_caps", {}),
                                 effective.get(country_name, {}))
                    record.setdefault("resources", {}).update(country_obj.resources)
            for country_name in adjusted:
                record = state["countries"][country_name]
                before = before_values[country_name]
                if resource in MILITARY_RESOURCES:
                    after = total_military_strength(record, resource)
                else:
                    try:
                        after = int(record.setdefault("resources", {}).get(resource, 0))
                    except (TypeError, ValueError):
                        after = before + intended[country_name]
                if before != after:
                    changes[country_name] = (before, after)
                if gameplay:
                    resource_change(state, source_kind="admin_resource", source_id=operation_id,
                                    cause_id=operation_id, country=country_name, resource=resource,
                                    before=before, requested_delta=intended[country_name], after=after,
                                    pool="aggregate" if resource in MILITARY_RESOURCES else "regular")
                elif before != after:
                    mark_recovery_cutover(state)

        self._database.commit(mutate)
        return changes, applied, total_countries

    def set_extra_resources(self, *, country: str, updates: list[tuple[str, int]],
                            actor_id: int | None = None,
                            gameplay: bool = True) -> None:
        operation_id = f"admin:{actor_id}:{uuid4().hex}"
        final_updates = dict(updates)

        def mutate(state: dict[str, Any]) -> None:
            record = state.get("countries", {}).get(country)
            if not record:
                return
            extras = record.setdefault("extra_resources", {})
            before = dict(extras)
            for name, amount in final_updates.items():
                if amount <= 0:
                    extras.pop(name, None)
                else:
                    extras[name] = int(amount)
            cleaned: dict[str, int] = {}
            for name, value in extras.items():
                try:
                    amount = int(value)
                except (TypeError, ValueError):
                    continue
                if amount > 0:
                    cleaned[name] = amount
            record["extra_resources"] = cleaned
            if record.get("resource_caps"):
                from ..domain.economy import enforce_caps as enforce_record_caps
                enforce_record_caps(record, state.get("resource_caps", {}),
                                    resolve_effective_modifiers(state, country))
            if gameplay:
                if any(name not in final_updates and before.get(name) != cleaned.get(name)
                       for name in before):
                    mark_recovery_cutover(state)
                for name, amount in final_updates.items():
                    try:
                        old = int(before.get(name, 0))
                    except (TypeError, ValueError):
                        mark_recovery_cutover(state)
                        continue
                    new = cleaned.get(name, 0)
                    resource_change(state, source_kind="admin_extra_resource",
                                    source_id=operation_id, cause_id=operation_id,
                                    country=country, resource=name, before=old,
                                    requested_delta=int(amount) - old, after=new)
            elif before != cleaned:
                mark_recovery_cutover(state)

        self._database.commit(mutate)

    def enforce_new_caps(self, caps: Mapping[str, Any]) -> None:
        """Normalize balances after a cap policy edit; this is not gameplay production."""

        def mutate(state: dict[str, Any]) -> None:
            effective = resolve_all_effective_modifiers(deepcopy(state))
            changed = False
            for name, record in state.get("countries", {}).items():
                payload = dict(record)
                payload.setdefault("name", name)
                country_obj = build_country(payload)
                enforce_caps(country_obj, caps, effective.get(name, {}))
                changed |= any(record.get("resources", {}).get(key) != value
                               for key, value in country_obj.resources.items())
                record.setdefault("resources", {}).update(country_obj.resources)
            if changed:
                mark_recovery_cutover(state)

        self._database.commit(mutate)

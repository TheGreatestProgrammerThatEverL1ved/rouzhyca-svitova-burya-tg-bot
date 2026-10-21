"""Execution authority supplied by immediate callers, never persisted in context."""
from enum import Enum


class EffectExecutionPolicy(Enum):
    STRICT = "strict"
    IMMEDIATE_DECISION_MONEY_DEBT = "immediate_decision_money_debt"

    def permits_debt(self, resource: str) -> bool:
        return self is EffectExecutionPolicy.IMMEDIATE_DECISION_MONEY_DEBT and resource == "money"

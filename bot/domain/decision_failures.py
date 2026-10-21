"""Compact private diagnostics; never part of public move summaries or persistence."""
from dataclasses import dataclass
from enum import Enum


class DecisionFailureReason(str, Enum):
    LOCAL_REQUIREMENTS = "local_requirements"
    HIDDEN_REQUIREMENTS = "hidden_requirements"
    NONFINANCIAL_PAYMENT = "nonfinancial_payment"
    DISABLED = "disabled"
    EXHAUSTED = "exhausted"
    UNAVAILABLE = "unavailable"
    CONFIGURATION = "configuration"
    SCHEDULING = "scheduling"


@dataclass(frozen=True)
class DecisionFailure:
    reason: DecisionFailureReason
    number: int | None
    name: str | None = None

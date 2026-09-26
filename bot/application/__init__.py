"""Application-level coordination for state-changing game use cases."""

from .countries import CountryService, PurchaseResult
from .decisions import DecisionResult, DecisionWarService
from .moves import MoveService
from .ownership import OwnershipResult, OwnershipService
from .resolutions import ResolutionResult, ResolutionService
from .trades import TradeExecutionResult, TradeService, TradeSignatureResult
from .triggers import TriggerResult, TriggerService

__all__ = [
    "CountryService",
    "DecisionResult",
    "DecisionWarService",
    "MoveService",
    "OwnershipResult",
    "OwnershipService",
    "PurchaseResult",
    "ResolutionResult",
    "ResolutionService",
    "TradeExecutionResult",
    "TradeSignatureResult",
    "TradeService",
    "TriggerResult",
    "TriggerService",
]

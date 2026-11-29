"""Bounded autonomous decision controller (FSM) with SQLite WAL & atomic epoch gate."""

from pinproof.controller.fsm import (
    AtomicEpochGate,
    BoundedPinProofController,
    EvidenceBundle,
    KillSwitchTrippedError,
    RunBudgets,
    RunResult,
    RunStatus,
    StateStore,
    TransientExtractionError,
    Verdict,
    VerificationOutcome,
)
from pinproof.controller.runner import run_bounded_fsm

__all__ = [
    "AtomicEpochGate",
    "BoundedPinProofController",
    "EvidenceBundle",
    "KillSwitchTrippedError",
    "RunBudgets",
    "RunResult",
    "RunStatus",
    "StateStore",
    "TransientExtractionError",
    "Verdict",
    "VerificationOutcome",
    "run_bounded_fsm",
]

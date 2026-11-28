"""Unit tests for the deterministic LangGraph orchestrator."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pinproof.contracts import (
    AuditRecord,
    BoardConstraints,
    CandidateSpec,
    EcoBundle,
    KiCadContext,
    PcnEvent,
    PolicyDecision,
    Tier,
    VerificationResult,
)
from pinproof.orchestrator.graph import OrchestratorDeps, build_orchestrator_graph
from pinproof.verifier.z3_kernel import Z3LdoVerifier


class _FakeTrigger:
    def __init__(self, event: PcnEvent | None) -> None:
        self._event = event

    def fetch_latest(self) -> PcnEvent | None:
        return self._event


class _FakeExtractor:
    def __init__(self, specs: dict[str, CandidateSpec]) -> None:
        self._specs = specs

    def extract(self, pdf_path: Path, candidate_mpn: str) -> CandidateSpec:
        return self._specs[candidate_mpn]


class _FakeStager:
    def __init__(self, ctx: KiCadContext) -> None:
        self._ctx = ctx
        self.staged: list[str] = []

    def read_context(self, project_dir: Path, target_ref: str) -> KiCadContext:
        return self._ctx

    def stage_eco(
        self,
        run_id: str,
        kicad_ctx: KiCadContext,
        candidate: CandidateSpec,
        verification: VerificationResult,
    ) -> EcoBundle:
        self.staged.append(candidate.mpn)
        return EcoBundle(
            run_id=run_id,
            candidate_mpn=candidate.mpn,
            tier=verification.tier,
            worktree_path=f".pinproof_worktrees/{run_id}",
            netlist_equal=True,
            status="PENDING_APPROVAL" if verification.tier == Tier.TIER_1 else "TIER_2_REDLINE",
        )


class _FakePolicyGate:
    def authorize(self, action: str, context: dict[str, Any]) -> PolicyDecision:
        return PolicyDecision(allowed=True, action=action, reason="ok", rule_id="TEST")


class _FakeKillSwitch:
    def __init__(self, killed: bool = False) -> None:
        self._killed = killed

    def register_pid(self, run_id: str, pid: int) -> None:
        pass

    def is_killed(self, run_id: str) -> bool:
        return self._killed

    def trigger_kill(self, run_id: str, reason: str) -> None:
        self._killed = True


class _FakeAudit:
    def __init__(self) -> None:
        self.records: list[AuditRecord] = []

    def append(self, run_id: str, event_type: str, payload: dict[str, Any]) -> AuditRecord:
        rec = AuditRecord(
            seq=len(self.records) + 1,
            run_id=run_id,
            event_type=event_type,
            payload=payload,
            prev_hash="0" * 64,
            record_hash="1" * 64,
        )
        self.records.append(rec)
        return rec

    def verify_chain(self) -> bool:
        return True


class _FakeMonitor:
    def __init__(self) -> None:
        self.events: list[tuple[str, str, dict[str, Any]]] = []

    def emit(self, run_id: str, stage: str, data: dict[str, Any]) -> None:
        self.events.append((run_id, stage, data))


def test_orchestrator_rejects_trap_then_stages_passing(
    mock_pcn_event: PcnEvent,
    mock_board_constraints: BoardConstraints,
    mock_kicad_context: KiCadContext,
    mock_trap_candidate: CandidateSpec,
    mock_passing_candidate: CandidateSpec,
) -> None:
    stager = _FakeStager(mock_kicad_context)
    audit = _FakeAudit()
    monitor = _FakeMonitor()
    deps = OrchestratorDeps(
        trigger=_FakeTrigger(mock_pcn_event),
        extractor=_FakeExtractor(
            {
                mock_trap_candidate.mpn: mock_trap_candidate,
                mock_passing_candidate.mpn: mock_passing_candidate,
            }
        ),
        verifier=Z3LdoVerifier(),
        stager=stager,
        policy_gate=_FakePolicyGate(),
        kill_switch=_FakeKillSwitch(),
        audit=audit,
        monitor=monitor,
    )
    graph = build_orchestrator_graph(deps)
    final_state = graph.invoke(
        {
            "run_id": "run-test-1",
            "project_dir": "kicad_project",
            "constraints": mock_board_constraints,
            "candidate_queue": [mock_trap_candidate.mpn, mock_passing_candidate.mpn],
        },
        config={"configurable": {"thread_id": "run-test-1"}},
    )
    assert final_state["outcome"] == "PENDING_APPROVAL"
    assert stager.staged == [mock_passing_candidate.mpn]
    assert len(monitor.events) >= 4
    assert len(audit.records) == len(monitor.events)


def test_orchestrator_halts_when_killed(
    mock_pcn_event: PcnEvent,
    mock_board_constraints: BoardConstraints,
    mock_kicad_context: KiCadContext,
    mock_passing_candidate: CandidateSpec,
) -> None:
    stager = _FakeStager(mock_kicad_context)
    deps = OrchestratorDeps(
        trigger=_FakeTrigger(mock_pcn_event),
        extractor=_FakeExtractor({mock_passing_candidate.mpn: mock_passing_candidate}),
        verifier=Z3LdoVerifier(),
        stager=stager,
        policy_gate=_FakePolicyGate(),
        kill_switch=_FakeKillSwitch(killed=True),
        audit=_FakeAudit(),
        monitor=_FakeMonitor(),
    )
    graph = build_orchestrator_graph(deps)
    final_state = graph.invoke(
        {
            "run_id": "run-killed",
            "project_dir": "kicad_project",
            "constraints": mock_board_constraints,
        },
        config={"configurable": {"thread_id": "run-killed"}},
    )
    assert final_state["outcome"] == "KILLED"
    assert stager.staged == []

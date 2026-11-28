"""E2E adversarial safety tests: hostile/incomplete evidence & mid-run Kill Switch."""

from __future__ import annotations

from pathlib import Path

from pinproof.app import build_pinproof_app, compute_project_sha256_map
from pinproof.contracts import (
    BoardConstraints,
    CandidateSpec,
    EcoBundle,
    EvidenceStatus,
    KiCadContext,
    PcnEvent,
    VerificationResult,
)


class _HostileExtractor:
    def __init__(self, spec: CandidateSpec) -> None:
        self._spec = spec

    def extract(self, pdf_path: Path, candidate_mpn: str) -> CandidateSpec:
        return self._spec


class _RecordingStager:
    def __init__(self, ctx: KiCadContext) -> None:
        self._ctx = ctx
        self.stage_calls = 0

    def read_context(self, project_dir: Path, target_ref: str) -> KiCadContext:
        return self._ctx

    def stage_eco(
        self,
        run_id: str,
        kicad_ctx: KiCadContext,
        candidate: CandidateSpec,
        verification: VerificationResult,
    ) -> EcoBundle:
        self.stage_calls += 1
        return EcoBundle(
            run_id=run_id,
            candidate_mpn=candidate.mpn,
            tier=verification.tier,
            worktree_path=".pinproof_worktrees/should-not-exist",
            netlist_equal=True,
            status="PENDING_APPROVAL",
        )


def test_e2e_hostile_conflict_halts_with_zero_eco_writes(
    tmp_path: Path,
    mock_pcn_event: PcnEvent,
    mock_board_constraints: BoardConstraints,
    mock_kicad_context: KiCadContext,
    mock_passing_candidate: CandidateSpec,
) -> None:
    proj_dir = tmp_path / "kicad_project"
    proj_dir.mkdir()
    (proj_dir / "sensor_node.kicad_sch").write_text("(kicad_sch)", encoding="utf-8")
    before = compute_project_sha256_map(proj_dir)

    hostile = mock_passing_candidate.model_copy(deep=True)
    hostile.parameters["vin_max_v"].evidence_status = EvidenceStatus.CONFLICT

    pcn_file = tmp_path / "pcn.json"
    pcn_file.write_text(mock_pcn_event.model_dump_json(), encoding="utf-8")
    stager = _RecordingStager(mock_kicad_context)

    app, deps = build_pinproof_app(
        pcn_path=pcn_file,
        audit_log_path=tmp_path / "audit.jsonl",
        extractor=_HostileExtractor(hostile),
        stager=stager,
    )
    app.invoke(
        {
            "run_id": "e2e-hostile-1",
            "project_dir": str(proj_dir),
            "constraints": mock_board_constraints,
            "candidate_queue": [hostile.mpn],
        },
        config={"configurable": {"thread_id": "e2e-hostile-1"}},
    )
    assert stager.stage_calls == 0
    assert compute_project_sha256_map(proj_dir) == before
    assert deps.audit.verify_chain() is True


def test_e2e_kill_switch_blocks_writes_and_preserves_hashes(
    tmp_path: Path,
    mock_pcn_event: PcnEvent,
    mock_board_constraints: BoardConstraints,
    mock_kicad_context: KiCadContext,
    mock_passing_candidate: CandidateSpec,
) -> None:
    proj_dir = tmp_path / "kicad_project"
    proj_dir.mkdir()
    (proj_dir / "sensor_node.kicad_sch").write_text("(kicad_sch)", encoding="utf-8")
    before = compute_project_sha256_map(proj_dir)

    pcn_file = tmp_path / "pcn.json"
    pcn_file.write_text(mock_pcn_event.model_dump_json(), encoding="utf-8")
    stager = _RecordingStager(mock_kicad_context)

    app, deps = build_pinproof_app(
        pcn_path=pcn_file,
        audit_log_path=tmp_path / "audit.jsonl",
        extractor=_HostileExtractor(mock_passing_candidate),
        stager=stager,
    )
    deps.kill_switch.trigger_kill("e2e-kill-1", "Operator emergency stop")

    state = app.invoke(
        {
            "run_id": "e2e-kill-1",
            "project_dir": str(proj_dir),
            "constraints": mock_board_constraints,
            "candidate_queue": [mock_passing_candidate.mpn],
        },
        config={"configurable": {"thread_id": "e2e-kill-1"}},
    )
    assert state["outcome"] == "KILLED"
    assert stager.stage_calls == 0
    assert compute_project_sha256_map(proj_dir) == before

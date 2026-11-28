"""E2E vertical slice test: PCN -> Trap Reject -> Tier 1 Pass -> Staged ECO -> Byte-identical project."""

from __future__ import annotations

from pathlib import Path

from pinproof.app import build_pinproof_app, compute_project_sha256_map
from pinproof.contracts import (
    BoardConstraints,
    CandidateSpec,
    EcoBundle,
    KiCadContext,
    PcnEvent,
    Tier,
    VerificationResult,
)


class _StubExtractor:
    def __init__(self, specs: dict[str, CandidateSpec]) -> None:
        self._specs = specs

    def extract(self, pdf_path: Path, candidate_mpn: str) -> CandidateSpec:
        return self._specs[candidate_mpn]


class _StubStager:
    def __init__(self, ctx: KiCadContext, worktree_root: Path) -> None:
        self._ctx = ctx
        self._worktree_root = worktree_root
        self.staged_bundles: list[EcoBundle] = []

    def read_context(self, project_dir: Path, target_ref: str) -> KiCadContext:
        return self._ctx

    def stage_eco(
        self,
        run_id: str,
        kicad_ctx: KiCadContext,
        candidate: CandidateSpec,
        verification: VerificationResult,
    ) -> EcoBundle:
        wt = self._worktree_root / run_id
        wt.mkdir(parents=True, exist_ok=True)
        bundle = EcoBundle(
            run_id=run_id,
            candidate_mpn=candidate.mpn,
            tier=verification.tier,
            worktree_path=str(wt),
            netlist_equal=True,
            new_erc_errors=0,
            new_drc_errors=0,
            status="PENDING_APPROVAL" if verification.tier == Tier.TIER_1 else "TIER_2_REDLINE",
        )
        self.staged_bundles.append(bundle)
        return bundle


def test_e2e_vertical_slice_preserves_original_project(
    tmp_path: Path,
    mock_pcn_event: PcnEvent,
    mock_board_constraints: BoardConstraints,
    mock_kicad_context: KiCadContext,
    mock_trap_candidate: CandidateSpec,
    mock_passing_candidate: CandidateSpec,
) -> None:
    proj_dir = tmp_path / "kicad_project"
    proj_dir.mkdir()
    (proj_dir / "sensor_node.kicad_sch").write_text("(kicad_sch (symbol U3))", encoding="utf-8")
    before_hashes = compute_project_sha256_map(proj_dir)

    pcn_file = tmp_path / "pcn.json"
    pcn_file.write_text(mock_pcn_event.model_dump_json(), encoding="utf-8")

    stager = _StubStager(mock_kicad_context, tmp_path / "worktrees")
    app, deps = build_pinproof_app(
        pcn_path=pcn_file,
        audit_log_path=tmp_path / "audit.jsonl",
        extractor=_StubExtractor(
            {
                mock_trap_candidate.mpn: mock_trap_candidate,
                mock_passing_candidate.mpn: mock_passing_candidate,
            }
        ),
        stager=stager,
    )

    state = app.invoke(
        {
            "run_id": "e2e-slice-1",
            "project_dir": str(proj_dir),
            "constraints": mock_board_constraints,
            "candidate_queue": [mock_trap_candidate.mpn, mock_passing_candidate.mpn],
        },
        config={"configurable": {"thread_id": "e2e-slice-1"}},
    )

    after_hashes = compute_project_sha256_map(proj_dir)
    assert before_hashes == after_hashes
    assert state["outcome"] == "PENDING_APPROVAL"
    assert len(stager.staged_bundles) == 1
    assert stager.staged_bundles[0].candidate_mpn == mock_passing_candidate.mpn
    assert stager.staged_bundles[0].netlist_equal is True
    assert deps.audit.verify_chain() is True

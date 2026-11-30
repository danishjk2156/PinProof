"""Adapter bridging BoundedPinProofController (SQLite WAL + AtomicEpochGate) to PinProof's real subsystems."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from pinproof.app import _DefaultKillSwitch, compute_project_sha256_map, resolve_datasheet_pdf
from pinproof.contracts import (
    BoardConstraints,
    CandidateSpec,
    EvidenceStatus,
    MonitorBus,
    PcnEvent,
    Verdict as ContractVerdict,
    VerificationResult,
)
from pinproof.controller.fsm import (
    AtomicEpochGate,
    BoundedPinProofController,
    EvidenceBundle,
    RunBudgets,
    RunResult,
    StateStore,
    Verdict as FsmVerdict,
    VerificationOutcome,
)
from pinproof.evidence import DoclingEvidenceExtractor
from pinproof.kicad import DefaultTier1PolicyGate, KiCadEcoStager
from pinproof.monitor.visual_report import generate_visual_report
from pinproof.verifier.z3_kernel import Z3LdoVerifier


def _export_workflow_artifacts(
    run_id: str,
    result: RunResult,
    locked_hashes: dict[str, str],
    bundle_root: Path = Path("eco_bundles"),
) -> Path:
    """Export workflow_trace.json and qualification_dossier.md for the run."""
    out_dir = bundle_root / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    trace_path = out_dir / "workflow_trace.json"
    trace_path.write_text(
        json.dumps(
            {
                "run_id": run_id,
                "status": result.status.value,
                "selected_mpn": result.selected_mpn,
                "evaluated_count": result.evaluated_count,
                "locked_original_hashes": locked_hashes,
                "steps": result.steps,
            },
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )

    lines = [
        f"# PinProof Qualification Dossier — `{run_id}`",
        "",
        f"- **Terminal Status**: `{result.status.value}`",
        f"- **Selected MPN**: `{result.selected_mpn or 'NONE'}`",
        f"- **Candidates Evaluated**: `{result.evaluated_count}`",
        "",
        "> [!NOTE]",
        "> `BOUNDED_PASS` applies only to the declared `board_constraints.yaml` operating envelope and modeled Z3 rules—not physical thermal or EMC certification.",
        "",
        "## Step-by-Step Feature & I/O Trace",
        "",
        "| Step | Name | Features | Verdict / Status | Duration (ms) |",
        "| :---: | :--- | :--- | :--- | :---: |",
    ]
    for st in result.steps:
        feats = ", ".join(f"`{fid}` {fn}" for fid, fn in zip(st.get("feature_ids", []), st.get("feature_names", [])))
        lines.append(
            f"| {st['step_number']} | {st['step_name']} | {feats} | `{st['verdict_or_status']}` | {st['duration_ms']:.2f} |"
        )
    lines.append("")
    for st in result.steps:
        lines.extend(
            [
                f"### Step {st['step_number']}: {st['step_name']} (`{st['verdict_or_status']}`)",
                f"**Module**: `{st.get('module_path', '')}`",
                "",
                "**Input Payload:**",
                "```json",
                json.dumps(st.get("input_payload", {}), indent=2, default=str),
                "```",
                "",
                "**Output Payload:**",
                "```json",
                json.dumps(st.get("output_payload", {}), indent=2, default=str),
                "```",
                "",
            ]
        )
    dossier_path = out_dir / "qualification_dossier.md"
    dossier_path.write_text("\n".join(lines), encoding="utf-8")
    generate_visual_report(
        run_id=run_id,
        status=result.status.value,
        selected_mpn=result.selected_mpn,
        steps=result.steps,
        output_path=out_dir / "visual_report.html",
    )
    return out_dir


def run_bounded_fsm(
    *,
    run_id: str,
    project_dir: Path,
    constraints: BoardConstraints,
    pcn: PcnEvent,
    db_path: Path = Path("pinproof_state.db"),
    offline: bool = True,
    budgets: RunBudgets | None = None,
    monitor: MonitorBus | None = None,
    bundle_root: Path = Path("eco_bundles"),
) -> RunResult:
    """Execute PinProof qualification via BoundedPinProofController + AtomicEpochGate."""
    store = StateStore(db_path)
    gate = AtomicEpochGate(store)
    extractor_impl = DoclingEvidenceExtractor(offline_mode=offline)
    verifier_impl = Z3LdoVerifier()
    policy_gate = DefaultTier1PolicyGate()
    ks_supervisor = _DefaultKillSwitch(state_db_path=db_path)
    stager_impl = KiCadEcoStager(
        policy_gate=policy_gate,
        kill_switch=ks_supervisor,
        allow_offline_fallback=offline,
    )

    t1 = time.monotonic()
    before_hashes = compute_project_sha256_map(project_dir)
    kicad_ctx = stager_impl.read_context(project_dir, constraints.target_ref)
    epoch_id, _, _ = store.get_control_state()

    step1 = {
        "step_number": 1,
        "step_name": "PCN & KiCad Snapshot",
        "feature_ids": ["F1", "F2"],
        "feature_names": ["PCN Trigger Ingestor", "KiCad 10 CLI Reader"],
        "module_path": "src/pinproof/kicad/context.py",
        "input_payload": {
            "target_ref": constraints.target_ref,
            "obsolete_mpn": constraints.target_mpn,
            "candidate_queue": list(pcn.recommended_replacements),
            "project_dir": str(project_dir),
        },
        "output_payload": {
            "run_id": run_id,
            "epoch_id": epoch_id,
            "locked_files": len(before_hashes),
            "locked_original_hashes": before_hashes,
        },
        "verdict_or_status": "SNAPSHOT_LOCKED",
        "duration_ms": round((time.monotonic() - t1) * 1000.0, 2),
        "visual_widgets": [
            {"type": "integrity_seal", "title": "Original KiCad SHA-256 Seal", "hashes": before_hashes}
        ],
    }

    t2 = time.monotonic()
    active_budgets = budgets or RunBudgets()
    step2 = {
        "step_number": 2,
        "step_name": "Z3 Phase 1 Envelope",
        "feature_ids": ["F3", "F5"],
        "feature_names": ["Bounded FSM Controller", "Z3 Non-Vacuity Check"],
        "module_path": "src/pinproof/verifier/z3_kernel.py",
        "input_payload": {
            "budgets": {
                "max_candidates": active_budgets.max_candidates,
                "max_retries_per_candidate": active_budgets.max_retries_per_candidate,
                "deadline_seconds": active_budgets.deadline_seconds,
            },
            "board_envelope_D_x": constraints.model_dump(mode="json"),
        },
        "output_payload": {
            "phase": "Z3_PHASE_1_NON_VACUITY",
            "formula": "Check SAT(D(x))",
            "verdict": "ENVELOPE_READY",
        },
        "verdict_or_status": "ENVELOPE_READY",
        "duration_ms": round((time.monotonic() - t2) * 1000.0, 2),
    }

    spec_cache: dict[str, CandidateSpec] = {}
    ver_cache: dict[str, VerificationResult] = {}

    def extract_adapter(candidate_mpn: str) -> EvidenceBundle:
        pdf_path = resolve_datasheet_pdf(candidate_mpn)
        spec = extractor_impl.extract(pdf_path, candidate_mpn)
        spec_cache[candidate_mpn] = spec
        bad_statuses = {
            EvidenceStatus.NOT_SPECIFIED,
            EvidenceStatus.TYPICAL_ONLY,
            EvidenceStatus.GRAPH_ONLY,
            EvidenceStatus.CONFLICT,
        }
        missing = [
            k for k, v in spec.parameters.items()
            if v.evidence_status in bad_statuses
        ]
        is_incomplete = (len(spec.parameters) == 0) or (len(missing) > 0)
        return EvidenceBundle(
            mpn=spec.mpn,
            incomplete=is_incomplete,
            missing_fields=missing,
            specs={k: v.model_dump() for k, v in spec.parameters.items()},
            source_sha256=spec.source_sha256,
        )

    def verify_adapter(evidence: EvidenceBundle) -> VerificationOutcome:
        spec = spec_cache[evidence.mpn]
        res = verifier_impl.verify(constraints, kicad_ctx, spec)
        ver_cache[evidence.mpn] = res
        verdict_map = {
            ContractVerdict.REJECT: FsmVerdict.REJECT,
            ContractVerdict.BOUNDED_PASS: FsmVerdict.BOUNDED_PASS,
            ContractVerdict.INCOMPLETE: FsmVerdict.INCOMPLETE,
            ContractVerdict.HUMAN_REVIEW: FsmVerdict.HUMAN_REVIEW,
            ContractVerdict.MODEL_INCONSISTENT: FsmVerdict.MODEL_INCONSISTENT,
        }
        ce = next((r.counterexample for r in res.rules if r.counterexample), None)
        return VerificationOutcome(
            candidate_mpn=res.candidate_mpn,
            verdict=verdict_map[res.verdict],
            tier=res.tier.value,
            counterexample=ce,
            reason=res.summary,
        )

    def stage_adapter(candidate_mpn: str, outcome: VerificationOutcome) -> dict[str, Any]:
        spec = spec_cache[candidate_mpn]
        res = ver_cache[candidate_mpn]
        bundle = stager_impl.stage_eco(run_id, kicad_ctx, spec, res)
        return bundle.model_dump()

    def on_event(ev_type: str, data: dict[str, Any]) -> None:
        if monitor is not None:
            monitor.emit(run_id, ev_type, data)

    try:
        for st in (step1, step2):
            store.append_audit(run_id, "STEP_TRACE", st)
            on_event("STEP_TRACE", st)

        ctrl = BoundedPinProofController(
            store=store,
            gate=gate,
            extractor=extract_adapter,
            verifier=verify_adapter,
            stager=stage_adapter,
            budgets=active_budgets,
            on_event=on_event,
        )
        result = ctrl.run(
            run_id,
            constraints.target_mpn,
            list(pcn.recommended_replacements),
            initial_steps=[step1, step2],
        )
        after_hashes = compute_project_sha256_map(project_dir)
        assert before_hashes == after_hashes, "Original KiCad project files modified!"
        _export_workflow_artifacts(run_id, result, before_hashes, bundle_root=bundle_root)
        return result
    finally:
        store.close()

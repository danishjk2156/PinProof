"""Unit tests for BoundedPinProofController, StateStore, and AtomicEpochGate."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pinproof.controller import (
    AtomicEpochGate,
    BoundedPinProofController,
    EvidenceBundle,
    RunStatus,
    StateStore,
    Verdict,
    VerificationOutcome,
)


def test_controller_autonomous_loop_and_atomic_kill_switch(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.db")
    gate = AtomicEpochGate(store)

    def extract(mpn: str) -> EvidenceBundle:
        if mpn == "LDO_MISSING_SPEC":
            return EvidenceBundle(mpn=mpn, incomplete=True, missing_fields=["vin_max_v"])
        return EvidenceBundle(mpn=mpn, specs={"vin_max_v": 3.6 if mpn == "LDO_TRAP_3V6" else 6.0})

    def verify(ev: EvidenceBundle) -> VerificationOutcome:
        if ev.mpn == "LDO_TRAP_3V6":
            return VerificationOutcome(
                ev.mpn, Verdict.REJECT, counterexample={"vin_v": 5.25, "limit_v": 3.6}, reason="VIN_OPERATING_MAX violated"
            )
        return VerificationOutcome(ev.mpn, Verdict.BOUNDED_PASS, tier="TIER_1", reason="All 8 modeled rules UNSAT")

    staged: list[str] = []

    def stage(mpn: str, outcome: VerificationOutcome) -> dict[str, Any]:
        staged.append(mpn)
        return {"worktree": f"eco/{mpn}", "netlist_equal": True}

    ctrl = BoundedPinProofController(store, gate, extract, verify, stage)
    r1 = ctrl.run("run-001", "LDO_EOL_OLD", ["LDO_TRAP_3V6", "LDO_MISSING_SPEC", "LDO_PASS_6V"])
    assert r1.status == RunStatus.PENDING_APPROVAL
    assert r1.selected_mpn == "LDO_PASS_6V"
    assert len(r1.rejected) == 1 and len(r1.incomplete) == 1
    assert staged == ["LDO_PASS_6V"]
    assert len(r1.steps) == 4
    assert r1.steps[0]["verdict_or_status"] == "REJECT"
    assert r1.steps[1]["verdict_or_status"] == "INCOMPLETE"
    assert r1.steps[2]["verdict_or_status"] == "BOUNDED_PASS"
    assert r1.steps[3]["verdict_or_status"] == "PENDING_APPROVAL"
    assert "input_payload" in r1.steps[0] and "output_payload" in r1.steps[0]
    assert len(r1.steps[0]["visual_widgets"]) >= 1

    from pinproof.monitor import generate_visual_report

    report_file = generate_visual_report(
        run_id="run-001",
        status=r1.status.value,
        selected_mpn=r1.selected_mpn,
        steps=r1.steps,
        output_path=tmp_path / "visual_report.html",
    )
    assert report_file.exists()
    assert "Toggle Raw JSON" in report_file.read_text(encoding="utf-8")

    def verify_kills(ev: EvidenceBundle) -> VerificationOutcome:
        store.trip_kill_switch("Operator pressed Kill Switch during verification")
        return VerificationOutcome(ev.mpn, Verdict.BOUNDED_PASS, tier="TIER_1")

    staged.clear()
    ctrl2 = BoundedPinProofController(store, gate, extract, verify_kills, stage)
    r2 = ctrl2.run("run-002", "LDO_EOL_OLD", ["LDO_PASS_6V"])
    assert r2.status == RunStatus.HALTED_KILLED
    assert staged == []

    ok, count = store.verify_audit_chain()
    assert ok and count > 0
    store.close()

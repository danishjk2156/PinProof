"""Pre-flight timing script verifying PinProof demo beats execute under 3 minutes."""

from __future__ import annotations

import tempfile
import time
from pathlib import Path

from pinproof.app import build_pinproof_app, compute_project_sha256_map
from pinproof.contracts import (
    BoardConstraints,
    CandidateSpec,
    CoutSpec,
    EcoBundle,
    EsrRange,
    EvidenceItem,
    EvidenceStatus,
    IoutEnvelope,
    KiCadContext,
    PcnEvent,
    RatingType,
    TempEnvelope,
    ThermalAssumptions,
    Tier,
    VerificationResult,
    VoltageEnvelope,
    VoutEnvelope,
)


def _ev(val: str, unit: str, rt: RatingType) -> EvidenceItem:
    return EvidenceItem(
        value=val,
        unit=unit,
        rating_type=rt,
        evidence_status=EvidenceStatus.GUARANTEED_BOUND,
        page=4,
        verbatim_text=f"{val} {unit}",
        source_sha256="a" * 64,
    )


def main() -> int:
    start = time.perf_counter()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        proj = root / "kicad_project"
        proj.mkdir()
        (proj / "sensor.kicad_sch").write_text("(kicad_sch)", encoding="utf-8")
        before = compute_project_sha256_map(proj)

        constraints = BoardConstraints(
            board_id="sensor-node-rev2",
            target_ref="U3",
            target_mpn="TLV70033DDCR",
            vin_v=VoltageEnvelope(min=4.75, nom=5.0, max=5.25, surge_max=6.0),
            vout_v=VoutEnvelope(nom=3.3, min_allowed=3.20, max_allowed=3.40),
            iout_a=IoutEnvelope(min=0.005, cont_max=0.150, peak_max=0.180),
            ambient_temp_c=TempEnvelope(min=-10.0, max=55.0),
            tj_max_allowed_c=125.0,
            cout=CoutSpec(mpn="CL10A106KP8NNNC", effective_uf=4.7, esr_ohm=EsrRange(min=0.005, max=0.05)),
            thermal_assumptions=ThermalAssumptions(rtheta_ja_c_per_w=180.0, board_layout_verified=False),
        )
        passing = CandidateSpec(
            mpn="TPS7A0533PDBVR",
            raw_mpn="TPS7A0533PDBVR",
            source_sha256="a" * 64,
            package_code="SOT-23-5 (DBV)",
            pin_map={"1": "IN", "2": "GND", "3": "EN", "4": "NC", "5": "OUT"},
            parameters={
                "vin_min_v": _ev("1.4", "V", RatingType.MIN),
                "vin_max_v": _ev("5.5", "V", RatingType.MAX),
                "vin_abs_max_v": _ev("6.0", "V", RatingType.ABS_MAX),
                "vout_nom_v": _ev("3.3", "V", RatingType.NOM),
                "vout_tol_pct": _ev("1.5", "%", RatingType.MAX),
                "iout_max_a": _ev("0.200", "A", RatingType.MAX),
                "v_dropout_max_v": _ev("0.235", "V", RatingType.MAX),
                "iq_max_ua": _ev("3.0", "uA", RatingType.MAX),
                "cout_min_uf": _ev("1.0", "uF", RatingType.MIN),
                "cout_max_uf": _ev("47.0", "uF", RatingType.MAX),
                "esr_min_ohm": _ev("0.001", "Ohm", RatingType.MIN),
                "esr_max_ohm": _ev("1.0", "Ohm", RatingType.MAX),
                "rtheta_ja_c_per_w": _ev("185.0", "C/W", RatingType.MAX),
                "tj_max_c": _ev("125.0", "C", RatingType.MAX),
            },
        )
        pcn = PcnEvent(
            event_id="pcn-preflight",
            source="local_fixture",
            affected_mpn="TLV70033DDCR",
            manufacturer="Texas Instruments",
            status="EOL",
            notice_id="PCN-2026-001",
            recommended_replacements=["TPS7A0533PDBVR"],
        )
        pcn_path = root / "pcn.json"
        pcn_path.write_text(pcn.model_dump_json(), encoding="utf-8")

        class _Ext:
            def extract(self, pdf_path: Path, candidate_mpn: str) -> CandidateSpec:
                return passing

        class _Stg:
            def read_context(self, project_dir: Path, target_ref: str) -> KiCadContext:
                return KiCadContext(
                    project_dir=str(project_dir),
                    target_ref=target_ref,
                    target_mpn="TLV70033DDCR",
                    package_code="SOT-23-5 (DBV)",
                    pin_map={"1": "IN", "2": "GND", "3": "EN", "4": "NC", "5": "OUT"},
                )

            def stage_eco(
                self, run_id: str, kicad_ctx: KiCadContext, candidate: CandidateSpec, verification: VerificationResult
            ) -> EcoBundle:
                return EcoBundle(
                    run_id=run_id,
                    candidate_mpn=candidate.mpn,
                    tier=verification.tier,
                    worktree_path=str(root / "wt"),
                    netlist_equal=True,
                    status="PENDING_APPROVAL" if verification.tier == Tier.TIER_1 else "TIER_2_REDLINE",
                )

        app, deps = build_pinproof_app(
            pcn_path=pcn_path,
            audit_log_path=root / "audit.jsonl",
            extractor=_Ext(),
            stager=_Stg(),
        )
        res = app.invoke(
            {"run_id": "preflight-1", "project_dir": str(proj), "constraints": constraints},
            config={"configurable": {"thread_id": "preflight-1"}},
        )
        assert res["outcome"] == "PENDING_APPROVAL"
        assert compute_project_sha256_map(proj) == before
        assert deps.audit.verify_chain() is True

    elapsed = time.perf_counter() - start
    print(f"PinProof demo preflight passed in {elapsed:.2f}s (< 180s budget).")
    return 0 if elapsed < 180.0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

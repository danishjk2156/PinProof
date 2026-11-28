"""Two-phase Z3 formal verification kernel for PinProof LDO substitution."""

from __future__ import annotations

from fractions import Fraction
from typing import Any

import z3

from pinproof.contracts import (
    BoardConstraints,
    CandidateSpec,
    EvidenceItem,
    EvidenceStatus,
    KiCadContext,
    RuleCheckResult,
    Tier,
    Verdict,
    VerificationResult,
    Z3Status,
)
from pinproof.verifier.units import UnitNormalizationError, normalize_to_si

# Verified pin-function synonym map (unrecognized labels stay UNKNOWN -> INCOMPLETE)
PIN_SYNONYMS: dict[str, str] = {
    "IN": "IN",
    "VIN": "IN",
    "V_IN": "IN",
    "VCC": "IN",
    "VDD": "IN",
    "OUT": "OUT",
    "VOUT": "OUT",
    "V_OUT": "OUT",
    "GND": "GND",
    "VSS": "GND",
    "GROUND": "GND",
    "EN": "EN",
    "ENABLE": "EN",
    "CE": "EN",
    "SHDN": "EN",
    "NC": "NC",
    "DNC": "NC",
    "N/C": "NC",
    "BP": "BP",
    "BYP": "BP",
    "ADJ": "ADJ",
    "FB": "ADJ",
}


def _to_z3_real(val: Fraction | float | int) -> z3.RatNumRef:
    frac = val if isinstance(val, Fraction) else Fraction(str(val))
    return z3.Q(frac.numerator, frac.denominator)


def _canonical_pin(raw_label: str, pin_num: str | None = None) -> str:
    key = raw_label.strip().upper()
    if key in PIN_SYNONYMS:
        return PIN_SYNONYMS[key]
    if pin_num is not None and key.endswith(f"_{pin_num.strip().upper()}"):
        base = key[: -(len(pin_num.strip()) + 1)]
        if base in PIN_SYNONYMS:
            return PIN_SYNONYMS[base]
    return "UNKNOWN"


def _model_to_dict(model: z3.ModelRef, vars_map: dict[str, z3.ArithRef]) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, sym in vars_map.items():
        val = model.eval(sym, model_completion=True)
        try:
            out[name] = str(round(float(val.as_fraction()), 6))
        except Exception:
            out[name] = str(val)
    return out


class Z3LdoVerifier:
    """Deterministic two-phase Z3 refutation verifier implementing VerificationKernel."""

    def __init__(self, timeout_ms: int = 2000, iq_budget_a: Fraction = Fraction(10, 1000)) -> None:
        self.timeout_ms = timeout_ms
        self.iq_budget_a = iq_budget_a

    def _extract_guaranteed(
        self,
        candidate: CandidateSpec,
        param_name: str,
        expected_dim: str,
    ) -> tuple[Fraction | None, RuleCheckResult | None]:
        """Extract a guaranteed-bound SI value or return a fail-closed RuleCheckResult."""
        item: EvidenceItem | None = candidate.parameters.get(param_name)
        if item is None or item.evidence_status == EvidenceStatus.NOT_SPECIFIED:
            return None, RuleCheckResult(
                rule_id=param_name.upper(),
                status=Verdict.INCOMPLETE,
                z3_result=Z3Status.SKIPPED,
                message=f"Critical parameter '{param_name}' is missing or NOT_SPECIFIED.",
            )
        if item.evidence_status in {EvidenceStatus.TYPICAL_ONLY, EvidenceStatus.GRAPH_ONLY}:
            return None, RuleCheckResult(
                rule_id=param_name.upper(),
                status=Verdict.INCOMPLETE,
                z3_result=Z3Status.SKIPPED,
                evidence_ref={"page": item.page, "source_sha256": item.source_sha256},
                message=f"Parameter '{param_name}' is {item.evidence_status.value}; cannot auto-pass.",
            )
        if item.evidence_status == EvidenceStatus.CONFLICT:
            return None, RuleCheckResult(
                rule_id=param_name.upper(),
                status=Verdict.INCOMPLETE,
                z3_result=Z3Status.SKIPPED,
                evidence_ref={"page": item.page, "source_sha256": item.source_sha256},
                message=f"Parameter '{param_name}' has CONFLICT status; quarantined and halted.",
            )
        try:
            si_val, _ = normalize_to_si(item.value, item.unit, expected_dimension=expected_dim)
            return si_val, None
        except UnitNormalizationError as exc:
            return None, RuleCheckResult(
                rule_id=param_name.upper(),
                status=Verdict.INCOMPLETE,
                z3_result=Z3Status.SKIPPED,
                evidence_ref={"page": item.page, "source_sha256": item.source_sha256},
                message=f"Unit/value normalization failed for '{param_name}': {exc}",
            )

    def _build_domain(
        self,
        constraints: BoardConstraints,
    ) -> tuple[z3.Solver, dict[str, z3.ArithRef]]:
        solver = z3.Solver()
        solver.set("timeout", self.timeout_ms)

        vin = z3.Real("vin_v")
        vout = z3.Real("vout_v")
        iout = z3.Real("iout_a")
        ta = z3.Real("ta_c")
        cout_f = z3.Real("cout_f")
        esr_ohm = z3.Real("esr_ohm")

        vars_map: dict[str, z3.ArithRef] = {
            "vin_v": vin,
            "vout_v": vout,
            "iout_a": iout,
            "ta_c": ta,
            "cout_f": cout_f,
            "esr_ohm": esr_ohm,
        }

        solver.assert_and_track(
            z3.And(vin >= _to_z3_real(constraints.vin_v.min), vin <= _to_z3_real(constraints.vin_v.max)),
            "domain_vin",
        )
        solver.assert_and_track(
            z3.And(
                vout >= _to_z3_real(constraints.vout_v.min_allowed),
                vout <= _to_z3_real(constraints.vout_v.max_allowed),
            ),
            "domain_vout",
        )
        solver.assert_and_track(
            z3.And(
                iout >= _to_z3_real(constraints.iout_a.min),
                iout <= _to_z3_real(constraints.iout_a.cont_max),
            ),
            "domain_iout",
        )
        solver.assert_and_track(
            z3.And(
                ta >= _to_z3_real(constraints.ambient_temp_c.min),
                ta <= _to_z3_real(constraints.ambient_temp_c.max),
            ),
            "domain_ta",
        )
        cout_si = Fraction(str(constraints.cout.effective_uf)) * Fraction(1, 1_000_000)
        solver.assert_and_track(cout_f == _to_z3_real(cout_si), "domain_cout")
        solver.assert_and_track(
            z3.And(
                esr_ohm >= _to_z3_real(constraints.cout.esr_ohm.min),
                esr_ohm <= _to_z3_real(constraints.cout.esr_ohm.max),
            ),
            "domain_esr",
        )
        return solver, vars_map

    def _check_rule(
        self,
        rule_id: str,
        solver: z3.Solver,
        vars_map: dict[str, z3.ArithRef],
        safety_predicate: z3.BoolRef,
        evidence_ref: dict[str, Any] | None = None,
    ) -> RuleCheckResult:
        """Phase 2 refutation: check D(x) ∧ ¬S_k(x)."""
        solver.push()
        try:
            solver.add(z3.Not(safety_predicate))
            res = solver.check()
            if res == z3.sat:
                cx = _model_to_dict(solver.model(), vars_map)
                return RuleCheckResult(
                    rule_id=rule_id,
                    status=Verdict.REJECT,
                    z3_result=Z3Status.SAT,
                    counterexample=cx,
                    evidence_ref=evidence_ref,
                    message=f"Counterexample found violating {rule_id}.",
                )
            if res == z3.unsat:
                return RuleCheckResult(
                    rule_id=rule_id,
                    status=Verdict.BOUNDED_PASS,
                    z3_result=Z3Status.UNSAT,
                    evidence_ref=evidence_ref,
                    message=f"No violation found for {rule_id} inside declared envelope.",
                )
            return RuleCheckResult(
                rule_id=rule_id,
                status=Verdict.INCOMPLETE,
                z3_result=Z3Status.UNKNOWN,
                evidence_ref=evidence_ref,
                message=f"Solver returned UNKNOWN/timeout for {rule_id}; halting fail-closed.",
            )
        finally:
            solver.pop()

    def _check_physical_parity(
        self,
        kicad_ctx: KiCadContext,
        candidate: CandidateSpec,
    ) -> RuleCheckResult:
        """Check pin-number/function parity (with synonym map) and package/footprint match."""
        # Check for unrecognized pin labels first (fail closed -> INCOMPLETE)
        for pin_num, raw_fn in candidate.pin_map.items():
            if _canonical_pin(raw_fn, pin_num) == "UNKNOWN":
                return RuleCheckResult(
                    rule_id="PHYSICAL_DROPIN_PARITY",
                    status=Verdict.INCOMPLETE,
                    z3_result=Z3Status.SKIPPED,
                    message=f"Unrecognized candidate pin {pin_num} label {raw_fn!r}; halting as INCOMPLETE.",
                )
        for pin_num, raw_fn in kicad_ctx.pin_map.items():
            if _canonical_pin(raw_fn, pin_num) == "UNKNOWN":
                return RuleCheckResult(
                    rule_id="PHYSICAL_DROPIN_PARITY",
                    status=Verdict.INCOMPLETE,
                    z3_result=Z3Status.SKIPPED,
                    message=f"Unrecognized KiCad pin {pin_num} label {raw_fn!r}; halting as INCOMPLETE.",
                )

        cand_pins = {k: _canonical_pin(v, k) for k, v in candidate.pin_map.items()}
        kicad_pins = {k: _canonical_pin(v, k) for k, v in kicad_ctx.pin_map.items()}

        pkg_match = (
            candidate.package_code.strip().lower() == kicad_ctx.package_code.strip().lower()
            if kicad_ctx.package_code
            else True
        )
        fp_match = (
            candidate.footprint.strip().lower() == kicad_ctx.footprint.strip().lower()
            if (kicad_ctx.footprint and candidate.footprint)
            else True
        )
        pin_match = cand_pins == kicad_pins

        if not (pkg_match and fp_match and pin_match):
            return RuleCheckResult(
                rule_id="PHYSICAL_DROPIN_PARITY",
                status=Verdict.HUMAN_REVIEW,
                z3_result=Z3Status.SKIPPED,
                counterexample={
                    "package_match": pkg_match,
                    "footprint_match": fp_match,
                    "pin_match": pin_match,
                    "kicad_pins": kicad_pins,
                    "candidate_pins": cand_pins,
                },
                message="Pin/package/footprint mismatch; escalated to TIER_2 HUMAN_REVIEW.",
            )

        return RuleCheckResult(
            rule_id="PHYSICAL_DROPIN_PARITY",
            status=Verdict.BOUNDED_PASS,
            z3_result=Z3Status.SKIPPED,
            message="Exact pin-function, package, and footprint parity confirmed.",
        )

    def verify(
        self,
        constraints: BoardConstraints,
        kicad_ctx: KiCadContext,
        candidate: CandidateSpec,
    ) -> VerificationResult:
        """Run Phase 1 non-vacuity and Phase 2 per-rule refutation across all 8 MVP LDO checks."""
        solver, vars_map = self._build_domain(constraints)
        phase1_res = solver.check()

        if phase1_res == z3.unsat:
            core = [str(c) for c in solver.unsat_core()]
            return VerificationResult(
                candidate_mpn=candidate.mpn,
                verdict=Verdict.MODEL_INCONSISTENT,
                tier=Tier.NONE,
                phase1_domain_sat=False,
                rules=[],
                summary=f"Phase 1 operating domain D(x) is UNSAT (unsat core: {core}).",
            )
        if phase1_res == z3.unknown:
            return VerificationResult(
                candidate_mpn=candidate.mpn,
                verdict=Verdict.INCOMPLETE,
                tier=Tier.NONE,
                phase1_domain_sat=False,
                rules=[],
                summary="Phase 1 operating domain D(x) returned UNKNOWN/timeout.",
            )

        rules: list[RuleCheckResult] = []
        vin = vars_map["vin_v"]
        vout = vars_map["vout_v"]
        iout = vars_map["iout_a"]
        ta = vars_map["ta_c"]
        cout_f = vars_map["cout_f"]
        esr_ohm = vars_map["esr_ohm"]

        def _ref(name: str) -> dict[str, Any] | None:
            item = candidate.parameters.get(name)
            return {"page": item.page, "source_sha256": item.source_sha256} if item else None

        # 1. VIN operating & abs-max
        vin_min, err1 = self._extract_guaranteed(candidate, "vin_min_v", "V")
        vin_max, err2 = self._extract_guaranteed(candidate, "vin_max_v", "V")
        vin_abs, err3 = self._extract_guaranteed(candidate, "vin_abs_max_v", "V")
        if err1 or err2 or err3:
            rules.append(err1 or err2 or err3)  # type: ignore[arg-type]
        else:
            assert vin_min is not None and vin_max is not None and vin_abs is not None
            pred = z3.And(
                vin >= _to_z3_real(vin_min),
                vin <= _to_z3_real(vin_max),
                _to_z3_real(constraints.vin_v.surge_max) <= _to_z3_real(vin_abs),
            )
            rules.append(
                self._check_rule("VIN_OPERATING_AND_ABS_MAX", solver, vars_map, pred, _ref("vin_max_v"))
            )

        # 2. VOUT accuracy
        vout_nom, err1 = self._extract_guaranteed(candidate, "vout_nom_v", "V")
        vout_tol, err2 = self._extract_guaranteed(candidate, "vout_tol_pct", "%")
        if err1 or err2:
            rules.append(err1 or err2)  # type: ignore[arg-type]
        else:
            assert vout_nom is not None and vout_tol is not None
            band_min = vout_nom * (Fraction(1) - vout_tol / Fraction(100))
            band_max = vout_nom * (Fraction(1) + vout_tol / Fraction(100))
            pred = z3.And(
                _to_z3_real(band_min) >= _to_z3_real(constraints.vout_v.min_allowed),
                _to_z3_real(band_max) <= _to_z3_real(constraints.vout_v.max_allowed),
            )
            rules.append(self._check_rule("VOUT_ACCURACY", solver, vars_map, pred, _ref("vout_nom_v")))

        # 3. IOUT load range
        iout_max, err1 = self._extract_guaranteed(candidate, "iout_max_a", "A")
        if err1:
            rules.append(err1)
        else:
            assert iout_max is not None
            pred = z3.And(
                iout <= _to_z3_real(iout_max),
                _to_z3_real(constraints.iout_a.peak_max) <= _to_z3_real(iout_max),
            )
            rules.append(self._check_rule("IOUT_LOAD_RANGE", solver, vars_map, pred, _ref("iout_max_a")))

        # 4. Dropout headroom: VIN - VOUT(max) >= VDO(max)
        vdo_max, err1 = self._extract_guaranteed(candidate, "v_dropout_max_v", "V")
        if err1:
            rules.append(err1)
        else:
            assert vdo_max is not None
            pred = (vin - _to_z3_real(constraints.vout_v.max_allowed)) >= _to_z3_real(vdo_max)
            rules.append(
                self._check_rule("DROPOUT_HEADROOM", solver, vars_map, pred, _ref("v_dropout_max_v"))
            )

        # 5. Quiescent current (Iq)
        iq_max, err1 = self._extract_guaranteed(candidate, "iq_max_ua", "A")
        if err1:
            rules.append(err1)
        else:
            assert iq_max is not None
            pred = z3.And(
                _to_z3_real(iq_max) >= _to_z3_real(0),
                _to_z3_real(iq_max) <= _to_z3_real(self.iq_budget_a),
            )
            rules.append(self._check_rule("IQ_SHUTDOWN", solver, vars_map, pred, _ref("iq_max_ua")))

        # 6. COUT & ESR stability window
        c_min, err1 = self._extract_guaranteed(candidate, "cout_min_uf", "F")
        c_max, err2 = self._extract_guaranteed(candidate, "cout_max_uf", "F")
        e_min, err3 = self._extract_guaranteed(candidate, "esr_min_ohm", "Ohm")
        e_max, err4 = self._extract_guaranteed(candidate, "esr_max_ohm", "Ohm")
        if err1 or err2 or err3 or err4:
            rules.append(err1 or err2 or err3 or err4)  # type: ignore[arg-type]
        else:
            assert c_min is not None and c_max is not None and e_min is not None and e_max is not None
            pred = z3.And(
                cout_f >= _to_z3_real(c_min),
                cout_f <= _to_z3_real(c_max),
                esr_ohm >= _to_z3_real(e_min),
                esr_ohm <= _to_z3_real(e_max),
            )
            rules.append(self._check_rule("COUT_ESR_SCREEN", solver, vars_map, pred, _ref("esr_max_ohm")))

        # 7. Thermal screen: TA + (VIN - VOUT) * IOUT * RthetaJA <= TJ_max
        rth, err1 = self._extract_guaranteed(candidate, "rtheta_ja_c_per_w", "C/W")
        tj_max, err2 = self._extract_guaranteed(candidate, "tj_max_c", "C")
        if err1 or err2:
            rules.append(err1 or err2)  # type: ignore[arg-type]
        else:
            assert rth is not None and tj_max is not None
            rth_eff = max(rth, Fraction(str(constraints.thermal_assumptions.rtheta_ja_c_per_w)))
            tj_limit = min(tj_max, Fraction(str(constraints.tj_max_allowed_c)))
            pred = ta + (vin - vout) * iout * _to_z3_real(rth_eff) <= _to_z3_real(tj_limit)
            rules.append(
                self._check_rule("THERMAL_SCREEN", solver, vars_map, pred, _ref("rtheta_ja_c_per_w"))
            )

        # 8. Physical drop-in parity
        rules.append(self._check_physical_parity(kicad_ctx, candidate))

        # Aggregate conservative verdict
        statuses = {r.status for r in rules}
        if Verdict.REJECT in statuses:
            overall_verdict = Verdict.REJECT
            tier = Tier.NONE
        elif Verdict.INCOMPLETE in statuses:
            overall_verdict = Verdict.INCOMPLETE
            tier = Tier.NONE
        elif Verdict.HUMAN_REVIEW in statuses:
            overall_verdict = Verdict.HUMAN_REVIEW
            tier = Tier.TIER_2
        else:
            overall_verdict = Verdict.BOUNDED_PASS
            tier = Tier.TIER_1

        return VerificationResult(
            candidate_mpn=candidate.mpn,
            verdict=overall_verdict,
            tier=tier,
            phase1_domain_sat=True,
            rules=rules,
            summary=f"Verdict={overall_verdict.value}, Tier={tier.value} across {len(rules)} checks.",
        )

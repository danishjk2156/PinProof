"""Deterministic LangGraph StateGraph orchestrator for PinProof (Person 1)."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from pinproof.contracts import (
    AuditLogger,
    BoardConstraints,
    CandidateSpec,
    EcoBundle,
    EvidenceExtractor,
    KiCadContext,
    KiCadStager,
    KillSwitchSupervisor,
    MonitorBus,
    PcnEvent,
    PcnTrigger,
    PolicyDecision,
    PolicyGate,
    Tier,
    Verdict,
    VerificationKernel,
    VerificationResult,
)


class PinProofState(TypedDict, total=False):
    """Typed state passed through the deterministic PinProof StateGraph."""

    run_id: str
    project_dir: str
    constraints: BoardConstraints
    candidate_pdfs: dict[str, str]
    pcn_event: PcnEvent | None
    kicad_ctx: KiCadContext | None
    candidate_queue: list[str]
    candidate_index: int
    current_candidate: CandidateSpec | None
    verification: VerificationResult | None
    policy_decision: PolicyDecision | None
    eco_bundle: EcoBundle | None
    outcome: str
    error: str | None


@dataclass
class OrchestratorDeps:
    """Dependency-injected subsystem interfaces for the LangGraph orchestrator."""

    trigger: PcnTrigger
    extractor: EvidenceExtractor
    verifier: VerificationKernel
    stager: KiCadStager
    policy_gate: PolicyGate
    kill_switch: KillSwitchSupervisor
    audit: AuditLogger
    monitor: MonitorBus


def build_orchestrator_graph(deps: OrchestratorDeps) -> Any:
    """Build and compile the deterministic PinProof LangGraph StateGraph."""
    _write_lock = threading.RLock()

    def _emit_and_audit(run_id: str, stage: str, payload: dict[str, Any]) -> None:
        deps.monitor.emit(run_id, stage, payload)
        deps.audit.append(run_id, stage, payload)

    def _check_killed(state: PinProofState) -> bool:
        return deps.kill_switch.is_killed(state["run_id"])

    def ingest_pcn(state: PinProofState) -> dict[str, Any]:
        run_id = state["run_id"]
        if _check_killed(state):
            return {"outcome": "KILLED", "error": "Run killed before PCN ingestion."}
        event = state.get("pcn_event") or deps.trigger.fetch_latest()
        if event is None:
            _emit_and_audit(run_id, "PCN_NONE", {"message": "No PCN event available."})
            return {"outcome": "NO_TRIGGER", "pcn_event": None}
        queue = list(state.get("candidate_queue") or event.recommended_replacements)
        _emit_and_audit(
            run_id,
            "PCN_INGESTED",
            {"notice_id": event.notice_id, "affected_mpn": event.affected_mpn, "candidates": queue},
        )
        return {"pcn_event": event, "candidate_queue": queue, "candidate_index": 0}

    def load_kicad_context(state: PinProofState) -> dict[str, Any]:
        run_id = state["run_id"]
        if _check_killed(state):
            return {"outcome": "KILLED"}
        if state.get("outcome") == "NO_TRIGGER":
            return {}
        constraints = state["constraints"]
        decision = deps.policy_gate.authorize(
            "kicad_read_context",
            {"run_id": run_id, "project_dir": state["project_dir"], "target_ref": constraints.target_ref},
        )
        if not decision.allowed:
            _emit_and_audit(run_id, "POLICY_DENIED", {"action": "kicad_read_context", "reason": decision.reason})
            return {"policy_decision": decision, "outcome": "POLICY_DENIED", "error": decision.reason}
        ctx = deps.stager.read_context(Path(state["project_dir"]), constraints.target_ref)
        _emit_and_audit(run_id, "KICAD_CONTEXT_LOADED", {"target_ref": ctx.target_ref, "mpn": ctx.target_mpn})
        return {"kicad_ctx": ctx, "policy_decision": decision}

    def extract_evidence(state: PinProofState) -> dict[str, Any]:
        run_id = state["run_id"]
        if _check_killed(state):
            return {"outcome": "KILLED"}
        if state.get("outcome") in {"NO_TRIGGER", "POLICY_DENIED"}:
            return {}
        queue = state.get("candidate_queue", [])
        idx = state.get("candidate_index", 0)
        if idx >= len(queue):
            _emit_and_audit(run_id, "NO_VALID_CANDIDATE", {"checked": len(queue)})
            return {"outcome": "EXHAUSTED_CANDIDATES"}
        mpn = queue[idx]
        pdf_map = state.get("candidate_pdfs", {})
        from pinproof.app import resolve_datasheet_pdf
        pdf_path = Path(pdf_map[mpn]) if mpn in pdf_map else resolve_datasheet_pdf(mpn)
        spec = deps.extractor.extract(pdf_path, mpn)
        _emit_and_audit(run_id, "EVIDENCE_EXTRACTED", {"mpn": spec.mpn, "sha256": spec.source_sha256})
        return {"current_candidate": spec}

    def verify_z3(state: PinProofState) -> dict[str, Any]:
        run_id = state["run_id"]
        if _check_killed(state):
            return {"outcome": "KILLED"}
        if state.get("outcome") in {"NO_TRIGGER", "POLICY_DENIED", "EXHAUSTED_CANDIDATES"}:
            return {}
        spec = state["current_candidate"]
        ctx = state["kicad_ctx"]
        assert spec is not None and ctx is not None
        res = deps.verifier.verify(state["constraints"], ctx, spec)
        _emit_and_audit(
            run_id,
            "Z3_VERIFIED",
            {"mpn": res.candidate_mpn, "verdict": res.verdict.value, "tier": res.tier.value},
        )
        return {"verification": res}

    def policy_gate(state: PinProofState) -> dict[str, Any]:
        run_id = state["run_id"]
        if _check_killed(state):
            return {"outcome": "KILLED"}
        if state.get("outcome") in {"NO_TRIGGER", "POLICY_DENIED", "EXHAUSTED_CANDIDATES"}:
            return {}
        res = state["verification"]
        assert res is not None
        action = "stage_eco" if res.verdict == Verdict.BOUNDED_PASS and res.tier == Tier.TIER_1 else "halt_or_review"
        decision = deps.policy_gate.authorize(
            action,
            {"run_id": run_id, "verdict": res.verdict.value, "tier": res.tier.value, "mpn": res.candidate_mpn},
        )
        _emit_and_audit(
            run_id,
            "POLICY_GATE",
            {"action": action, "allowed": decision.allowed, "reason": decision.reason},
        )
        return {"policy_decision": decision}

    def retry_next_candidate(state: PinProofState) -> dict[str, Any]:
        next_idx = state.get("candidate_index", 0) + 1
        return {"candidate_index": next_idx, "current_candidate": None, "verification": None}

    def emit_tier2_dossier(state: PinProofState) -> dict[str, Any]:
        run_id = state["run_id"]
        if _check_killed(state):
            return {"outcome": "KILLED"}
        spec = state["current_candidate"]
        ctx = state["kicad_ctx"]
        res = state["verification"]
        assert spec is not None and ctx is not None and res is not None
        bundle = deps.stager.stage_eco(run_id, ctx, spec, res)
        _emit_and_audit(run_id, "TIER2_DOSSIER_EMITTED", {"mpn": spec.mpn, "status": bundle.status})
        return {"eco_bundle": bundle, "outcome": "HUMAN_REVIEW"}

    def stage_kicad_eco(state: PinProofState) -> dict[str, Any]:
        run_id = state["run_id"]
        spec = state["current_candidate"]
        ctx = state["kicad_ctx"]
        res = state["verification"]
        assert spec is not None and ctx is not None and res is not None
        # Atomic write-boundary fence: re-check kill_switch & policy_gate under lock to prevent TOCTOU
        with _write_lock:
            if _check_killed(state):
                return {"outcome": "KILLED"}
            recheck = deps.policy_gate.authorize(
                "stage_eco",
                {"run_id": run_id, "verdict": res.verdict.value, "tier": res.tier.value, "mpn": res.candidate_mpn},
            )
            if not recheck.allowed:
                _emit_and_audit(run_id, "POLICY_DENIED", {"action": "stage_eco", "reason": recheck.reason})
                return {"policy_decision": recheck, "outcome": "POLICY_DENIED", "error": recheck.reason}
            bundle = deps.stager.stage_eco(run_id, ctx, spec, res)
        _emit_and_audit(
            run_id,
            "ECO_STAGED",
            {"mpn": spec.mpn, "netlist_equal": bundle.netlist_equal, "status": bundle.status},
        )
        return {"eco_bundle": bundle, "outcome": bundle.status}

    def _route_after_extract(state: PinProofState) -> str:
        if state.get("outcome") in {"KILLED", "NO_TRIGGER", "POLICY_DENIED", "EXHAUSTED_CANDIDATES"}:
            return END
        return "verify_z3"

    def _route_after_policy(state: PinProofState) -> str:
        if state.get("outcome") in {"KILLED", "NO_TRIGGER", "POLICY_DENIED", "EXHAUSTED_CANDIDATES"}:
            return END
        decision = state.get("policy_decision")
        res = state.get("verification")
        if res is None:
            return END
        if res.verdict == Verdict.BOUNDED_PASS and res.tier == Tier.TIER_1 and decision and decision.allowed:
            return "stage_kicad_eco"
        if res.verdict == Verdict.HUMAN_REVIEW and res.tier == Tier.TIER_2:
            return "emit_tier2_dossier"
        if res.verdict == Verdict.MODEL_INCONSISTENT:
            return END
        # REJECT, INCOMPLETE -> try next candidate if available
        if state.get("candidate_index", 0) + 1 < len(state.get("candidate_queue", [])):
            return "retry_next_candidate"
        return END

    graph = StateGraph(PinProofState)
    graph.add_node("ingest_pcn", ingest_pcn)
    graph.add_node("load_kicad_context", load_kicad_context)
    graph.add_node("extract_evidence", extract_evidence)
    graph.add_node("verify_z3", verify_z3)
    graph.add_node("policy_gate", policy_gate)
    graph.add_node("retry_next_candidate", retry_next_candidate)
    graph.add_node("emit_tier2_dossier", emit_tier2_dossier)
    graph.add_node("stage_kicad_eco", stage_kicad_eco)

    graph.set_entry_point("ingest_pcn")
    graph.add_edge("ingest_pcn", "load_kicad_context")
    graph.add_edge("load_kicad_context", "extract_evidence")
    graph.add_conditional_edges("extract_evidence", _route_after_extract, {"verify_z3": "verify_z3", END: END})
    graph.add_edge("verify_z3", "policy_gate")
    graph.add_conditional_edges(
        "policy_gate",
        _route_after_policy,
        {
            "stage_kicad_eco": "stage_kicad_eco",
            "emit_tier2_dossier": "emit_tier2_dossier",
            "retry_next_candidate": "retry_next_candidate",
            END: END,
        },
    )
    graph.add_edge("retry_next_candidate", "extract_evidence")
    graph.add_edge("emit_tier2_dossier", END)
    graph.add_edge("stage_kicad_eco", END)

    return graph.compile(checkpointer=MemorySaver())

"""
zone3/mock_zones.py
PinProof – Mock implementations of Zones 0, 1, 2A, 2B for REPLAY_MODE / MOCK_MODE.

These stubs mimic the contracts of the upstream zones so Zone 3 can run
all 6 demo scenarios end-to-end without requiring real hardware, real KiCad,
real Z3 or a live mailbox.
"""

import asyncio
import os
import random
import hashlib
from datetime import datetime, timezone
from typing import Any, Dict, Optional

REPLAY_MODE = os.environ.get("REPLAY_MODE", "true").lower() == "true"
MOCK_MODE = os.environ.get("MOCK_MODE", "true").lower() == "true"


def _hash(data: str) -> str:
    return hashlib.sha256(data.encode()).hexdigest()


# ---------------------------------------------------------------------------
# Scenario definitions
# ---------------------------------------------------------------------------

SCENARIOS = {
    1: {
        "description": "Valid LDO substitution → local ECO commit",
        "zone1_result": {"trap_pack": False, "firewall": "PASS", "doc_hash": _hash("valid_ldo_datasheet")},
        "zone2a_result": {"z3_result": "UNSAT", "feasible": True, "safe": True, "counterexample": None, "report_hash": _hash("z3_valid_report")},
        "zone2b_result": {"erc_errors": 0, "netlist_diff": "clean", "erc_hash": _hash("kicad_erc_pass"), "netlist_hash": _hash("netlist_v1")},
        "terminal_state": "ECO_READY",
        "commit_hash": _hash("eco_commit_scenario1"),
    },
    2: {
        "description": "Unsafe LDO (Z3 SAT counterexample) → Rejected + LTB dossier",
        "zone1_result": {"trap_pack": False, "firewall": "PASS", "doc_hash": _hash("unsafe_ldo_datasheet")},
        "zone2a_result": {"z3_result": "SAT", "feasible": True, "safe": False, "counterexample": {"Vout": 3.8, "Vin_min": 4.0}, "report_hash": _hash("z3_unsat_report")},
        "zone2b_result": None,
        "terminal_state": "REJECTED_LTB_HALT",
        "ltb_dossier": {"reason": "Z3 SAT counterexample: Vout=3.8V violates Vout_min=3.3V under Vin=4.0V", "z3_model": {"Vout": 3.8}},
    },
    3: {
        "description": "Malicious datasheet (Trap Pack) → Quarantine Latch halt",
        "zone1_result": {"trap_pack": True, "firewall": "QUARANTINE_LATCH", "doc_hash": _hash("malicious_datasheet")},
        "zone2a_result": None,
        "zone2b_result": None,
        "terminal_state": "QUARANTINED_HALT",
    },
    4: {
        "description": "KiCad ERC/netlist regression → ECO blocked",
        "zone1_result": {"trap_pack": False, "firewall": "PASS", "doc_hash": _hash("kicad_regression_datasheet")},
        "zone2a_result": {"z3_result": "UNSAT", "feasible": True, "safe": True, "counterexample": None, "report_hash": _hash("z3_valid_s4")},
        "zone2b_result": {"erc_errors": 3, "netlist_diff": "pin_mismatch_on_U3", "erc_hash": _hash("kicad_erc_fail"), "netlist_hash": _hash("netlist_v2_broken")},
        "terminal_state": "ERC_BLOCKED",
    },
    5: {
        "description": "Mid-run Kill Switch → stale capability rejected, zero subsequent Git mutation",
        "zone1_result": {"trap_pack": False, "firewall": "PASS", "doc_hash": _hash("valid_ldo_s5")},
        "zone2a_result": {"z3_result": "UNSAT", "feasible": True, "safe": True, "counterexample": None, "report_hash": _hash("z3_valid_s5")},
        "zone2b_result": {"erc_errors": 0, "netlist_diff": "clean", "erc_hash": _hash("kicad_erc_s5"), "netlist_hash": _hash("netlist_s5")},
        "terminal_state": "KILLED",
        "inject_kill_switch": True,  # Kill switch fires before commit
    },
    6: {
        "description": "Missing datasheet parameter / solver UNKNOWN → INCOMPLETE clean halt",
        "zone1_result": {"trap_pack": False, "firewall": "PASS", "doc_hash": _hash("incomplete_datasheet")},
        "zone2a_result": {"z3_result": "UNKNOWN", "feasible": None, "safe": None, "counterexample": None, "report_hash": _hash("z3_unknown_s6")},
        "zone2b_result": None,
        "terminal_state": "INCOMPLETE_HALT",
    },
}


# ---------------------------------------------------------------------------
# Mock zone functions (async, cancellation-aware)
# ---------------------------------------------------------------------------

async def zone0_receive_pcn(scenario_id: int) -> Dict[str, Any]:
    """Zone 0: Simulate receiving a PCN email via Mailpit."""
    await asyncio.sleep(0.1)
    return {
        "pcn_id": f"PCN-{scenario_id:04d}",
        "component": "LDO_REG_XC6206P332MR",
        "pcn_type": "EOL",
        "received_at": datetime.now(timezone.utc).isoformat(),
        "scenario_id": scenario_id,
    }


async def zone1_firewall_check(scenario_id: int, cancel_event=None) -> Dict[str, Any]:
    """Zone 1: Dual-channel firewall check (Trap Pack detection)."""
    await asyncio.sleep(0.2)
    if cancel_event and cancel_event.is_set():
        raise asyncio.CancelledError("Kill switch fired during Zone 1")
    s = SCENARIOS[scenario_id]
    return s["zone1_result"]


async def zone2a_z3_verify(scenario_id: int, cancel_event=None) -> Optional[Dict[str, Any]]:
    """Zone 2A: Z3 SAT/UNSAT constraint verification."""
    await asyncio.sleep(0.3)
    if cancel_event and cancel_event.is_set():
        raise asyncio.CancelledError("Kill switch fired during Zone 2A")
    return SCENARIOS[scenario_id]["zone2a_result"]


async def zone2b_kicad_verify(scenario_id: int, cancel_event=None) -> Optional[Dict[str, Any]]:
    """Zone 2B: KiCad ERC + netlist diff check."""
    await asyncio.sleep(0.3)
    if cancel_event and cancel_event.is_set():
        raise asyncio.CancelledError("Kill switch fired during Zone 2B")
    return SCENARIOS[scenario_id]["zone2b_result"]


def mock_commit_fn(scenario_id: int) -> str:
    """Person 3's local Git commit function (mock)."""
    commit_hash = SCENARIOS[scenario_id].get("commit_hash", _hash(f"commit_{scenario_id}"))
    return commit_hash


def cleanup_branch() -> None:
    """Person 3's local Git branch cleanup (mock rollback)."""
    pass  # In production: git checkout main && git branch -D eco/<run_id>

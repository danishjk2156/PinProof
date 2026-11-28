"""
tests/test_zone3_e2e.py
PinProof – Zone 3 End-to-End Acceptance Tests

Covers all 6 required demo scenarios and the three primary acceptance criteria:
  1. All 6 scenarios execute end-to-end with the expected terminal states.
  2. Tampering with any SQLite audit row causes /audit/verify to return valid=False
     with the exact broken_at index.
  3. Kill Switch mid-run increments global_epoch, cancels the worker, rejects
     the stale capability token at the commit gate, and all this happens in <1 second.
"""

import asyncio
import os
import sqlite3
import time
import uuid
from pathlib import Path

import pytest
import pytest_asyncio

# Point tests at a temp DB
TEST_DB = Path("test_pinproof.db")
os.environ["DB_PATH"] = str(TEST_DB)

from zone3.audit_log import (
    get_all_logs,
    init_db,
    seal_entry,
    verify_chain,
    GENESIS_HASH,
    _get_conn,
)
from zone3.kill_switch import (
    authorize_and_execute_commit,
    deregister_execution,
    get_current_epoch,
    init_kill_switch_db,
    is_kill_active,
    issue_token,
    register_execution,
    reset_kill_switch,
    set_sse_broadcaster,
    trigger_kill_switch,
)
from zone3.mock_zones import SCENARIOS
from zone3.orchestrator import run_scenario


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def fresh_db():
    """Wipe and re-create the test database before every test."""
    import gc

    def _wipe():
        gc.collect()
        for suffix in ("", "-wal", "-shm"):
            p = Path(f"{TEST_DB}{suffix}")
            if p.exists():
                try:
                    p.unlink()
                except PermissionError:
                    pass

    _wipe()
    init_db()
    init_kill_switch_db()
    yield
    _wipe()


@pytest.fixture(autouse=True)
def mock_sse(monkeypatch):
    """Replace the SSE broadcaster with a no-op for unit tests."""
    async def _noop(event):
        pass
    set_sse_broadcaster(_noop)


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _db_conn():
    conn = sqlite3.connect(str(TEST_DB))
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


# ===========================================================================
# ACCEPTANCE TEST 1: All 6 scenarios reach the expected terminal state
#                    with zero unintended Git mutations
# ===========================================================================

@pytest.mark.asyncio
@pytest.mark.parametrize("scenario_id,expected_terminal", [
    (1, "ECO_READY"),
    (2, "REJECTED_LTB_HALT"),
    (3, "QUARANTINED_HALT"),
    (4, "ERC_BLOCKED"),
    (5, "KILLED"),
    (6, "INCOMPLETE_HALT"),
])
async def test_scenario_terminal_states(scenario_id, expected_terminal):
    """Each scenario must end in the exact expected terminal state."""
    execution_id = str(uuid.uuid4())
    result = await run_scenario(scenario_id=scenario_id, execution_id=execution_id)

    assert result["terminal_state"] == expected_terminal, (
        f"Scenario {scenario_id}: expected {expected_terminal}, got {result['terminal_state']}"
    )


@pytest.mark.asyncio
async def test_scenario1_produces_commit():
    """Scenario 1 must produce a commit hash in ECO_READY state."""
    result = await run_scenario(scenario_id=1, execution_id=str(uuid.uuid4()))
    assert result["terminal_state"] == "ECO_READY"
    assert result["commit_result"]["commit_result"] is not None


@pytest.mark.asyncio
async def test_scenario2_includes_ltb_dossier():
    """Scenario 2 must include an LTB dossier with a Z3 counterexample reason."""
    result = await run_scenario(scenario_id=2, execution_id=str(uuid.uuid4()))
    assert result["terminal_state"] == "REJECTED_LTB_HALT"
    assert "ltb_dossier" in result
    assert result["ltb_dossier"]["reason"]


@pytest.mark.asyncio
async def test_scenario3_trap_pack_quarantine():
    """Scenario 3 must halt at QUARANTINED_HALT before reaching Z3."""
    result = await run_scenario(scenario_id=3, execution_id=str(uuid.uuid4()))
    assert result["terminal_state"] == "QUARANTINED_HALT"
    # Zone2a and Zone2b must NOT have been reached (no commit)
    logs = get_all_logs()
    z3_states = [e for e in logs if "Z3_VERIFY" in e["event_type"]]
    assert len(z3_states) == 0, "Z3 should not have been reached in scenario 3"


@pytest.mark.asyncio
async def test_scenario5_no_git_mutation():
    """
    Scenario 5: Kill Switch fires before commit.
    The terminal state must be KILLED and no ECO_COMMITTED entry must exist.
    """
    result = await run_scenario(scenario_id=5, execution_id=str(uuid.uuid4()))
    assert result["terminal_state"] == "KILLED"

    logs = get_all_logs()
    committed = [e for e in logs if e["event_type"] == "ECO_COMMITTED"]
    assert len(committed) == 0, "No Git mutation must occur when Kill Switch fires before commit"


# ===========================================================================
# ACCEPTANCE TEST 2: Audit chain tamper detection
# ===========================================================================

def test_audit_verify_valid_chain():
    """A fresh chain with correct entries must verify as valid."""
    seal_entry("TEST_A", {"x": 1})
    seal_entry("TEST_B", {"x": 2})
    seal_entry("TEST_C", {"x": 3})

    result = verify_chain()
    assert result["valid"] is True
    assert result["checked_entries"] == 3
    assert result["broken_at"] is None


def test_audit_verify_tampered_payload():
    """Tampering with a payload field must cause verify to return valid=False with broken_at."""
    seal_entry("STEP_1", {"value": "original_1"})
    seal_entry("STEP_2", {"value": "original_2"})
    seal_entry("STEP_3", {"value": "original_3"})

    # Tamper: overwrite payload of row id=2
    conn = _db_conn()
    conn.execute(
        "UPDATE audit_entries SET payload=? WHERE id=2",
        ('{"value":"TAMPERED"}',)
    )
    conn.commit()
    conn.close()

    result = verify_chain()
    assert result["valid"] is False
    assert result["broken_at"] == 2


def test_audit_verify_tampered_hash():
    """Directly overwriting an entry_hash must cause chain break detection."""
    seal_entry("STEP_1", {"v": 1})
    seal_entry("STEP_2", {"v": 2})

    conn = _db_conn()
    conn.execute(
        "UPDATE audit_entries SET entry_hash='deadbeef' * 8 WHERE id=1"
    )
    conn.commit()
    conn.close()

    result = verify_chain()
    assert result["valid"] is False


def test_audit_verify_empty_chain():
    """An empty chain must be valid with zero checked entries."""
    result = verify_chain()
    assert result["valid"] is True
    assert result["checked_entries"] == 0


def test_audit_genesis_anchor():
    """First entry's prev_hash must equal GENESIS_HASH."""
    seal_entry("FIRST", {"k": "v"})
    logs = get_all_logs()
    assert logs[0]["prev_hash"] == GENESIS_HASH


# ===========================================================================
# ACCEPTANCE TEST 3: Kill Switch timing, epoch increment, stale token rejection
# ===========================================================================

@pytest.mark.asyncio
async def test_kill_switch_increments_epoch():
    """Kill Switch must atomically increment global_epoch."""
    epoch_before = get_current_epoch()
    await trigger_kill_switch(cleanup_branch_fn=None)
    epoch_after = get_current_epoch()
    assert epoch_after == epoch_before + 1


@pytest.mark.asyncio
async def test_kill_switch_rejects_stale_token():
    """
    A capability token issued before Kill Switch fires must be rejected
    at the commit gate even if the guard check runs AFTER the epoch incremented.
    """
    execution_id = str(uuid.uuid4())
    cancel_event = register_execution(execution_id)
    stale_token = issue_token(execution_id)  # epoch = 0

    # Fire kill switch (epoch → 1)
    await trigger_kill_switch(cleanup_branch_fn=None)

    # Attempt to commit with stale token
    with pytest.raises(RuntimeError, match=r"STALE_TOKEN|KILLED"):
        await authorize_and_execute_commit(
            execution_id=execution_id,
            token=stale_token,
            commit_fn=lambda: "should_not_run",
        )

    deregister_execution(execution_id)


@pytest.mark.asyncio
async def test_kill_switch_speed():
    """Kill Switch must complete (epoch increment + audit seal + SSE) in under 1 second."""
    t0 = time.monotonic()
    await trigger_kill_switch(cleanup_branch_fn=None)
    elapsed = time.monotonic() - t0
    assert elapsed < 1.0, f"Kill Switch took {elapsed:.3f}s (must be < 1.0s)"


@pytest.mark.asyncio
async def test_kill_switch_seals_audit_entry():
    """Kill Switch must seal a KILL_SWITCH_TRIGGERED entry into the audit log."""
    await trigger_kill_switch(cleanup_branch_fn=None)
    logs = get_all_logs()
    kill_entries = [e for e in logs if e["event_type"] == "KILL_SWITCH_TRIGGERED"]
    assert len(kill_entries) == 1
    assert kill_entries[0]["payload"]["new_epoch"] == 1


@pytest.mark.asyncio
async def test_kill_active_flag():
    """After Kill Switch, is_kill_active() must return True."""
    assert is_kill_active() is False
    await trigger_kill_switch(cleanup_branch_fn=None)
    assert is_kill_active() is True


@pytest.mark.asyncio
async def test_reset_kill_switch():
    """reset_kill_switch() must clear kill_active without changing the epoch."""
    await trigger_kill_switch(cleanup_branch_fn=None)
    epoch = get_current_epoch()
    reset_kill_switch()
    assert is_kill_active() is False
    assert get_current_epoch() == epoch  # epoch is NOT reset


# ===========================================================================
# ACCEPTANCE TEST 4: Authorized commit gate (happy path)
# ===========================================================================

@pytest.mark.asyncio
async def test_authorized_commit_happy_path():
    """A valid token with the correct epoch must pass the commit gate."""
    execution_id = str(uuid.uuid4())
    register_execution(execution_id)
    token = issue_token(execution_id)

    result = await authorize_and_execute_commit(
        execution_id=execution_id,
        token=token,
        commit_fn=lambda: "abc123deadbeef",
    )

    assert result["status"] == "committed"
    assert result["commit_result"] == "abc123deadbeef"

    # ECO_COMMITTED must be in audit log
    logs = get_all_logs()
    eco = [e for e in logs if e["event_type"] == "ECO_COMMITTED"]
    assert len(eco) == 1

    deregister_execution(execution_id)


# ===========================================================================
# ACCEPTANCE TEST 5: Multiple concurrent executions
# ===========================================================================

@pytest.mark.asyncio
async def test_concurrent_scenarios():
    """Multiple scenarios can run concurrently without corrupting the audit log."""
    tasks = [
        run_scenario(scenario_id=1, execution_id=str(uuid.uuid4())),
        run_scenario(scenario_id=2, execution_id=str(uuid.uuid4())),
        run_scenario(scenario_id=3, execution_id=str(uuid.uuid4())),
    ]
    results = await asyncio.gather(*tasks)
    terminals = [r["terminal_state"] for r in results]
    assert "ECO_READY" in terminals
    assert "REJECTED_LTB_HALT" in terminals
    assert "QUARANTINED_HALT" in terminals

    # Audit chain must remain valid after concurrent writes
    chain = verify_chain()
    assert chain["valid"] is True

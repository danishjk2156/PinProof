"""
zone3/kill_switch.py
PinProof – Synchronized Kill Switch & Commit Authorizer

Architecture:
  - global_epoch and kill_active are durably stored in SQLite.
  - authorize_and_execute_commit() uses BEGIN IMMEDIATE to atomically gate local Git commits.
  - POST /safety/kill-switch increments epoch, cancels active workers via asyncio.Event,
    triggers cleanup_branch(), seals an audit entry, and SSE-broadcasts the event.

Exact guarantee:
  "When the Kill Switch wins the final authorization race, no subsequent protected
   local Git mutation is permitted."
"""

import asyncio
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Callable, Dict, Optional

from zone3.audit_log import _get_conn, seal_entry

# Active execution registry {execution_id: asyncio.Event}
_active_executions: Dict[str, asyncio.Event] = {}
_sse_broadcaster: Optional[Callable] = None  # Injected by orchestrator


# ---------------------------------------------------------------------------
# Schema bootstrap (called from main.py init)
# ---------------------------------------------------------------------------

def init_kill_switch_db() -> None:
    with _get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS kill_switch_state (
                id          INTEGER PRIMARY KEY CHECK (id = 1),
                global_epoch INTEGER NOT NULL DEFAULT 0,
                kill_active  INTEGER NOT NULL DEFAULT 0
            )
        """)
        # Ensure a single row exists
        conn.execute("""
            INSERT OR IGNORE INTO kill_switch_state (id, global_epoch, kill_active)
            VALUES (1, 0, 0)
        """)
        conn.commit()


# ---------------------------------------------------------------------------
# Capability Token
# ---------------------------------------------------------------------------

class CapabilityToken:
    """Short-lived token issued at run start; invalidated when epoch advances."""

    def __init__(self, execution_id: str, epoch: int):
        self.token_id = str(uuid.uuid4())
        self.execution_id = execution_id
        self.epoch = epoch

    def __repr__(self):
        return f"CapabilityToken(exec={self.execution_id}, epoch={self.epoch})"


def issue_token(execution_id: str) -> CapabilityToken:
    """Issue a capability token for the current epoch."""
    epoch = get_current_epoch()
    return CapabilityToken(execution_id=execution_id, epoch=epoch)


# ---------------------------------------------------------------------------
# Epoch / state helpers
# ---------------------------------------------------------------------------

def get_current_epoch() -> int:
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT global_epoch FROM kill_switch_state WHERE id=1"
        ).fetchone()
        return row[0] if row else 0


def is_kill_active() -> bool:
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT kill_active FROM kill_switch_state WHERE id=1"
        ).fetchone()
        return bool(row[0]) if row else False


def register_execution(execution_id: str) -> asyncio.Event:
    """Register an execution and return a cancel_event for cooperative cancellation."""
    cancel_event = asyncio.Event()
    _active_executions[execution_id] = cancel_event
    return cancel_event


def deregister_execution(execution_id: str) -> None:
    _active_executions.pop(execution_id, None)


def set_sse_broadcaster(broadcaster: Callable) -> None:
    global _sse_broadcaster
    _sse_broadcaster = broadcaster


# ---------------------------------------------------------------------------
# Synchronized commit gate
# ---------------------------------------------------------------------------

async def authorize_and_execute_commit(
    execution_id: str,
    token: CapabilityToken,
    commit_fn: Callable,
) -> Dict:
    """
    Atomic commit authorization gate.

    1. Acquires a SQLite BEGIN IMMEDIATE transaction (exclusive write lock).
    2. Verifies kill_active=False, token.epoch == global_epoch, cancel_event not set.
    3. Runs commit_fn() while holding the lock.
    4. Seals ECO_COMMITTED audit row before releasing.

    Raises RuntimeError if any guard fails (kill switch won the race).
    """
    cancel_event = _active_executions.get(execution_id)

    # Pre-check cancel event (non-blocking fast path)
    if cancel_event and cancel_event.is_set():
        raise RuntimeError(f"[KILLED] Execution {execution_id} already cancelled before commit gate.")

    conn = _get_conn()
    try:
        # Acquire exclusive write lock
        conn.execute("BEGIN IMMEDIATE")

        # --- Guard checks (all inside the lock) ---
        row = conn.execute(
            "SELECT global_epoch, kill_active FROM kill_switch_state WHERE id=1"
        ).fetchone()
        current_epoch, kill_active = row

        if kill_active:
            conn.rollback()
            raise RuntimeError("[KILLED] Kill switch is active – commit rejected.")

        if token.epoch != current_epoch:
            conn.rollback()
            raise RuntimeError(
                f"[STALE_TOKEN] Token epoch {token.epoch} != current epoch {current_epoch}. "
                "Commit rejected."
            )

        # Re-check asyncio cancel event (cooperative)
        if cancel_event and cancel_event.is_set():
            conn.rollback()
            raise RuntimeError(f"[KILLED] Cancel event set for {execution_id} inside commit gate.")

        # --- Execute the local Git commit while holding the lock ---
        commit_result = await asyncio.get_event_loop().run_in_executor(None, commit_fn)

        # Seal ECO_COMMITTED before releasing the lock
        timestamp_iso = datetime.now(timezone.utc).isoformat()
        payload = {
            "execution_id": execution_id,
            "epoch": current_epoch,
            "commit_result": str(commit_result),
        }
        seal_entry(
            event_type="ECO_COMMITTED",
            payload=payload,
            execution_id=execution_id,
            epoch=current_epoch,
            conn=conn,
        )

        conn.commit()
        return {"status": "committed", "commit_result": commit_result, "epoch": current_epoch}

    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        raise
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Kill Switch trigger
# ---------------------------------------------------------------------------

async def trigger_kill_switch(cleanup_branch_fn: Optional[Callable] = None) -> Dict:
    """
    POST /safety/kill-switch handler logic.

    - BEGIN IMMEDIATE: increment epoch, mark kill_active=1.
    - Signal all active asyncio cancel events.
    - Seal KILL_SWITCH_TRIGGERED audit entry.
    - Call cleanup_branch_fn() (Person 3's local Git branch cleanup).
    - SSE-broadcast alert.
    """
    conn = _get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT global_epoch FROM kill_switch_state WHERE id=1"
        ).fetchone()
        new_epoch = (row[0] if row else 0) + 1

        conn.execute(
            "UPDATE kill_switch_state SET global_epoch=?, kill_active=1 WHERE id=1",
            (new_epoch,),
        )

        # Seal audit entry while holding the lock
        killed_executions = list(_active_executions.keys())
        seal_entry(
            event_type="KILL_SWITCH_TRIGGERED",
            payload={
                "new_epoch": new_epoch,
                "killed_executions": killed_executions,
                "triggered_at": datetime.now(timezone.utc).isoformat(),
            },
            epoch=new_epoch,
            conn=conn,
        )

        conn.commit()
    finally:
        conn.close()

    # Signal all active workers' cancel events
    for execution_id, cancel_event in list(_active_executions.items()):
        cancel_event.set()

    # Call Person 3's cleanup
    if cleanup_branch_fn:
        try:
            await asyncio.get_event_loop().run_in_executor(None, cleanup_branch_fn)
        except Exception as exc:
            pass  # Log but don't crash the kill switch

    # SSE broadcast
    alert = {
        "event": "KILL_SWITCH_TRIGGERED",
        "new_epoch": new_epoch,
        "killed_executions": killed_executions,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    if _sse_broadcaster:
        await _sse_broadcaster(alert)

    return {"status": "KILLED", "new_epoch": new_epoch, "killed_executions": killed_executions}


def reset_kill_switch() -> None:
    """Reset kill_active for testing / post-incident recovery (admin only)."""
    with _get_conn() as conn:
        conn.execute("UPDATE kill_switch_state SET kill_active=0 WHERE id=1")
        conn.commit()

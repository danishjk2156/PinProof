"""
zone3/audit_log.py
PinProof – SHA-256 Hash-Chained Audit Log (SQLite WAL mode)

Every pipeline state transition, document hash, Z3 report, KiCad ERC/netlist hash,
Kill Switch activation and Git commit hash is sealed into an immutable, hash-chained
audit_entries table.

hash_n = SHA256(prev_hash + canonical_json(payload) + timestamp_iso)

Exposed routes (registered in orchestrator.py):
  GET /audit/logs   – return all sealed entries
  GET /audit/verify – recompute full chain, return {valid, checked_entries, broken_at}
"""

import hashlib
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

DB_PATH = Path(os.environ.get("DB_PATH", "pinproof.db"))
_lock = threading.Lock()

GENESIS_HASH = "0" * 64  # Deterministic chain anchor


# ---------------------------------------------------------------------------
# Schema bootstrap
# ---------------------------------------------------------------------------

def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db() -> None:
    """Create audit_entries table if it does not exist."""
    with _get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS audit_entries (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type    TEXT    NOT NULL,
                payload       TEXT    NOT NULL,   -- canonical JSON
                timestamp_iso TEXT    NOT NULL,
                prev_hash     TEXT    NOT NULL,
                entry_hash    TEXT    NOT NULL UNIQUE,
                execution_id  TEXT,
                epoch         INTEGER
            )
        """)
        conn.commit()


# ---------------------------------------------------------------------------
# Core helpers
# ---------------------------------------------------------------------------

def _canonical_json(payload: Dict[str, Any]) -> str:
    """Deterministic JSON serialization (sorted keys, no extra whitespace)."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def _compute_hash(prev_hash: str, canonical_payload: str, timestamp_iso: str) -> str:
    raw = prev_hash + canonical_payload + timestamp_iso
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _latest_hash(conn: sqlite3.Connection) -> str:
    row = conn.execute(
        "SELECT entry_hash FROM audit_entries ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return row[0] if row else GENESIS_HASH


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def seal_entry(
    event_type: str,
    payload: Dict[str, Any],
    execution_id: Optional[str] = None,
    epoch: Optional[int] = None,
    conn: Optional[sqlite3.Connection] = None,
) -> Dict[str, Any]:
    """
    Seal a new entry into the audit log.
    If conn is supplied (inside a BEGIN IMMEDIATE transaction), the caller
    is responsible for commit/rollback; otherwise this function manages its own.
    Returns the sealed entry dict.
    """
    timestamp_iso = datetime.now(timezone.utc).isoformat()
    canonical_payload = _canonical_json(payload)

    managed = conn is None
    if managed:
        conn = _get_conn()

    try:
        with _lock:
            prev_hash = _latest_hash(conn)
            entry_hash = _compute_hash(prev_hash, canonical_payload, timestamp_iso)

            conn.execute(
                """
                INSERT INTO audit_entries
                    (event_type, payload, timestamp_iso, prev_hash, entry_hash, execution_id, epoch)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (event_type, canonical_payload, timestamp_iso, prev_hash,
                 entry_hash, execution_id, epoch),
            )

            if managed:
                conn.commit()

        return {
            "event_type": event_type,
            "payload": payload,
            "timestamp_iso": timestamp_iso,
            "prev_hash": prev_hash,
            "entry_hash": entry_hash,
            "execution_id": execution_id,
            "epoch": epoch,
        }
    finally:
        if managed:
            conn.close()


def get_all_logs() -> list:
    """Return all audit entries ordered by id ascending."""
    conn = _get_conn()
    try:
        rows = conn.execute(
            """
            SELECT id, event_type, payload, timestamp_iso, prev_hash, entry_hash,
                   execution_id, epoch
            FROM audit_entries ORDER BY id ASC
            """
        ).fetchall()
        return [
            {
                "id": r[0],
                "event_type": r[1],
                "payload": json.loads(r[2]),
                "timestamp_iso": r[3],
                "prev_hash": r[4],
                "entry_hash": r[5],
                "execution_id": r[6],
                "epoch": r[7],
            }
            for r in rows
        ]
    finally:
        conn.close()


def verify_chain() -> Dict[str, Any]:
    """
    Recompute the entire hash chain from the genesis hash.
    Returns {valid: bool, checked_entries: int, broken_at: int | None}.
    """
    conn = _get_conn()
    try:
        rows = conn.execute(
            """
            SELECT id, payload, timestamp_iso, prev_hash, entry_hash
            FROM audit_entries ORDER BY id ASC
            """
        ).fetchall()
    finally:
        conn.close()

    running_hash = GENESIS_HASH
    for idx, (row_id, payload_json, timestamp_iso, prev_hash_stored, entry_hash_stored) in enumerate(rows):
        # Verify prev_hash chain link
        if prev_hash_stored != running_hash:
            return {"valid": False, "checked_entries": idx, "broken_at": row_id}

        # Recompute expected hash
        expected = _compute_hash(running_hash, payload_json, timestamp_iso)
        if expected != entry_hash_stored:
            return {"valid": False, "checked_entries": idx, "broken_at": row_id}

        running_hash = entry_hash_stored

    return {"valid": True, "checked_entries": len(rows), "broken_at": None}

"""E2E audit tamper detection and offline CLI verification tests."""

from __future__ import annotations

from pathlib import Path

from pinproof.app import _DefaultJsonlAuditLogger, verify_audit_jsonl
from pinproof.cli import main as cli_main


def test_audit_chain_detects_tamper_and_cli_verifies(tmp_path: Path) -> None:
    log_path = tmp_path / "audit.jsonl"
    logger = _DefaultJsonlAuditLogger(log_path)
    logger.append("run-1", "PCN_INGESTED", {"mpn": "TLV70033DDCR"})
    logger.append("run-1", "Z3_VERIFIED", {"verdict": "BOUNDED_PASS"})

    ok, _ = verify_audit_jsonl(log_path)
    assert ok is True
    assert cli_main(["audit", "verify", str(log_path)]) == 0

    # Tamper 1 character in the payload
    tampered = log_path.read_text(encoding="utf-8").replace("BOUNDED_PASS", "BOUNDED_FAIL")
    log_path.write_text(tampered, encoding="utf-8")

    ok_after, msg = verify_audit_jsonl(log_path)
    assert ok_after is False
    assert "Tamper detected" in msg
    assert cli_main(["audit", "verify", str(log_path)]) == 1

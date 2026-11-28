"""Resource-limited Docling subprocess parser with Kill-Switch PID/PGID registration."""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ParsedTextBlock:
    """Single text or table block with PDF page and bounding-box provenance."""

    text: str
    page: int
    bbox: list[float] | None = None
    label: str = "text"


@dataclass(frozen=True)
class PdfParseResult:
    """Provenance-rich result from parsing a manufacturer datasheet PDF."""

    pdf_path: str
    source_sha256: str
    retrieved_at_utc: str
    parser: str
    page_count: int
    blocks: list[ParsedTextBlock] = field(default_factory=list)
    tables: list[dict[str, Any]] = field(default_factory=list)


def compute_sha256(path: Path) -> str:
    """Return lowercase hex SHA-256 digest of a file."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _terminate_process_group(proc: subprocess.Popen[str], pgid: int | None) -> None:
    """Force-terminate a subprocess and its process group cross-platform."""
    if sys.platform != "win32" and pgid is not None:
        try:
            os.killpg(pgid, signal.SIGKILL)
            return
        except ProcessLookupError:
            return
        except Exception:
            pass
    try:
        proc.kill()
    except Exception:
        pass


class DoclingSubprocessParser:
    """Executes Docling in an isolated, resource-limited subprocess."""

    def __init__(
        self,
        timeout_seconds: int = 90,
        max_memory_mb: int = 2048,
        max_cpu_seconds: int = 90,
        register_process: Callable[[int, int | None], None] | None = None,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.max_memory_mb = max_memory_mb
        self.max_cpu_seconds = max_cpu_seconds
        self.register_process = register_process

    def parse(self, pdf_path: Path) -> PdfParseResult:
        """Parse a PDF via docling_worker subprocess and return provenance blocks."""
        resolved = pdf_path.resolve()
        if not resolved.exists():
            raise FileNotFoundError(f"Datasheet PDF not found: {resolved}")

        sha256 = compute_sha256(resolved)
        retrieved_at = datetime.now(timezone.utc).isoformat()

        with tempfile.TemporaryDirectory(prefix="pinproof_docling_") as tmpdir:
            out_json = Path(tmpdir) / "docling_out.json"
            cmd = [
                sys.executable,
                "-m",
                "pinproof.evidence.docling_worker",
                str(resolved),
                str(out_json),
                str(self.max_memory_mb),
                str(self.max_cpu_seconds),
            ]
            popen_kwargs: dict[str, Any] = {
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
                "text": True,
            }
            if sys.platform == "win32":
                popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
            else:
                popen_kwargs["start_new_session"] = True

            proc = subprocess.Popen(cmd, **popen_kwargs)
            pgid: int | None = None
            if sys.platform != "win32":
                try:
                    pgid = os.getpgid(proc.pid)
                except Exception:
                    pgid = proc.pid
            else:
                pgid = proc.pid

            if self.register_process is not None:
                self.register_process(proc.pid, pgid)

            try:
                _stdout, stderr = proc.communicate(timeout=self.timeout_seconds)
            except subprocess.TimeoutExpired as exc:
                _terminate_process_group(proc, pgid)
                proc.wait(timeout=5)
                raise TimeoutError(
                    f"Docling subprocess timed out after {self.timeout_seconds}s for {resolved.name}"
                ) from exc

            if proc.returncode != 0:
                raise RuntimeError(
                    f"Docling worker exited with code {proc.returncode}: {stderr.strip()}"
                )

            raw = json.loads(out_json.read_text(encoding="utf-8"))

        blocks = [
            ParsedTextBlock(
                text=str(b.get("text", "")),
                page=int(b.get("page", 1)),
                bbox=b.get("bbox"),
                label=str(b.get("label", "text")),
            )
            for b in raw.get("blocks", [])
        ]
        return PdfParseResult(
            pdf_path=str(resolved),
            source_sha256=sha256,
            retrieved_at_utc=retrieved_at,
            parser=str(raw.get("parser", "docling")),
            page_count=int(raw.get("page_count", 0)),
            blocks=blocks,
            tables=list(raw.get("tables", [])),
        )

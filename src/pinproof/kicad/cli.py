"""Read-only KiCad 10 CLI subprocess wrapper, process-group Kill Switch integration, and SHA-256 hashing.

Note on KiCad 10 architecture:
Official KiCad documentation specifies that the IPC API in KiCad 9/10 requires a running GUI
instance and targets the PCB Editor only; headless Schematic Editor IPC arrives in KiCad 11.
PinProof therefore uses `kicad-cli` exclusively for headless read/export/ERC/DRC tasks and
never invokes the KiCad IPC API.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import subprocess
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pinproof.contracts import KillSwitchSupervisor

ProcessRegistrationCallback = Callable[[int, int], None]

KICAD_PROJECT_EXTENSIONS: frozenset[str] = frozenset(
    {".kicad_pro", ".kicad_sch", ".kicad_pcb"}
)
KICAD_PROJECT_FILENAMES: frozenset[str] = frozenset({"sym-lib-table", "fp-lib-table"})

# KiCad CLI returns exit code 5 when --exit-code-violations is active and violations exist.
KICAD_VIOLATIONS_EXIT_CODE = 5


class KiCadCliError(RuntimeError):
    """Base error raised when a KiCad CLI or isolated subprocess invocation fails."""


class KiCadCliNotFoundError(KiCadCliError):
    """Raised when the configured `kicad-cli` binary is not found on PATH."""


class KiCadProcessKilledError(KiCadCliError):
    """Raised when the Kill Switch terminates or blocks a KiCad/Git subprocess."""


class KiCadCliTimeoutError(KiCadCliError):
    """Raised when an isolated subprocess exceeds its execution timeout."""


@dataclass(frozen=True)
class SubprocessResult:
    """Captured output and process metadata from an isolated subprocess execution."""

    returncode: int
    stdout: str
    stderr: str
    command: tuple[str, ...]
    pid: int
    pgid: int


@dataclass(frozen=True)
class ViolationRecord:
    """Normalized ERC or DRC violation entry used for baseline-to-post delta comparison."""

    category: str
    rule_type: str
    severity: str
    description: str
    sheet: str = ""

    def signature(self) -> tuple[str, str, str, str, str]:
        return (self.category, self.rule_type, self.severity, self.description, self.sheet)


def compute_file_sha256(path: Path) -> str:
    """Return the lowercase hex SHA-256 digest of a single file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def compute_project_sha256_map(project_dir: Path) -> dict[str, str]:
    """Hash all KiCad project files inside `project_dir` deterministically (read-only)."""
    root = project_dir.resolve()
    if not root.exists():
        raise FileNotFoundError(f"KiCad project directory not found: {project_dir}")
    hashes: dict[str, str] = {}
    for file_path in sorted(root.rglob("*")):
        if not file_path.is_file():
            continue
        if file_path.suffix in KICAD_PROJECT_EXTENSIONS or file_path.name in KICAD_PROJECT_FILENAMES:
            rel = file_path.relative_to(root).as_posix()
            hashes[rel] = compute_file_sha256(file_path)
    return hashes


def verify_project_sha256_unchanged(
    project_dir: Path,
    expected_map: dict[str, str],
) -> tuple[bool, dict[str, str]]:
    """Verify every KiCad project file still matches its pre-run SHA-256 digest."""
    current_map = compute_project_sha256_map(project_dir)
    return current_map == expected_map, current_map


def _terminate_process_group(pgid: int, proc: subprocess.Popen[str]) -> None:
    """Terminate an entire POSIX process group cleanly (SIGTERM then SIGKILL)."""
    if pgid > 0 and hasattr(os, "killpg"):
        try:
            os.killpg(pgid, signal.SIGTERM)
        except ProcessLookupError:
            return
        except PermissionError:
            proc.terminate()
    else:
        proc.terminate()

    try:
        proc.wait(timeout=1.5)
        return
    except subprocess.TimeoutExpired:
        pass

    if pgid > 0 and hasattr(os, "killpg"):
        try:
            os.killpg(pgid, signal.SIGKILL)
        except ProcessLookupError:
            return
        except PermissionError:
            proc.kill()
    else:
        proc.kill()

    try:
        proc.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        pass


def run_isolated_subprocess(
    cmd: Sequence[str],
    *,
    cwd: Path | None = None,
    timeout_s: float = 120.0,
    register_process: ProcessRegistrationCallback | None = None,
    kill_switch: KillSwitchSupervisor | None = None,
    run_id: str | None = None,
    poll_interval_s: float = 0.05,
    env: dict[str, str] | None = None,
) -> SubprocessResult:
    """Execute a command in a new POSIX session (`start_new_session=True`) with Kill Switch hooks.

    Every `kicad-cli` and `git` subprocess in PinProof routes through this helper so that:
    1. Each child runs in its own process group (`pgid == pid`).
    2. Both `(pid, pgid)` and `KillSwitchSupervisor.register_pid(run_id, pid)` are registered
       immediately upon spawn.
    3. If the Kill Switch trips before or during execution, the entire process group is
       terminated immediately and `KiCadProcessKilledError` is raised.
    """
    if kill_switch is not None and run_id is not None and kill_switch.is_killed(run_id):
        raise KiCadProcessKilledError(
            f"Kill Switch already active for run '{run_id}'; blocked subprocess: {cmd[0]}"
        )

    cmd_list = [str(part) for part in cmd]
    proc = subprocess.Popen(
        cmd_list,
        cwd=str(cwd) if cwd is not None else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
        env=env,
    )

    try:
        pgid = os.getpgid(proc.pid) if hasattr(os, "getpgid") else proc.pid
    except ProcessLookupError:
        pgid = proc.pid

    if register_process is not None:
        register_process(proc.pid, pgid)
    if kill_switch is not None and run_id is not None:
        kill_switch.register_pid(run_id, proc.pid)

    deadline = time.monotonic() + timeout_s
    stdout = ""
    stderr = ""

    while True:
        if kill_switch is not None and run_id is not None and kill_switch.is_killed(run_id):
            _terminate_process_group(pgid, proc)
            raise KiCadProcessKilledError(
                f"Kill Switch terminated subprocess pid={proc.pid} pgid={pgid} ({cmd_list[0]})"
            )

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            _terminate_process_group(pgid, proc)
            raise KiCadCliTimeoutError(
                f"Subprocess timed out after {timeout_s:.1f}s: {' '.join(cmd_list)}"
            )

        step_timeout = min(poll_interval_s, remaining)
        try:
            stdout, stderr = proc.communicate(timeout=step_timeout)
            break
        except subprocess.TimeoutExpired:
            continue

    return SubprocessResult(
        returncode=proc.returncode if proc.returncode is not None else -1,
        stdout=stdout,
        stderr=stderr,
        command=tuple(cmd_list),
        pid=proc.pid,
        pgid=pgid,
    )


def extract_erc_violations(report: dict[str, Any]) -> list[ViolationRecord]:
    """Extract non-excluded violation records from a KiCad 10 ERC JSON report."""
    records: list[ViolationRecord] = []

    def _collect(items: Sequence[dict[str, Any]], sheet_path: str) -> None:
        for item in items:
            if item.get("excluded", False):
                continue
            records.append(
                ViolationRecord(
                    category="erc",
                    rule_type=str(item.get("type", "unknown")),
                    severity=str(item.get("severity", "error")).lower(),
                    description=str(item.get("description", "")),
                    sheet=sheet_path,
                )
            )

    for sheet in report.get("sheets", []):
        sheet_path = str(sheet.get("path", "/"))
        _collect(sheet.get("violations", []), sheet_path)

    if "violations" in report and isinstance(report["violations"], list):
        _collect(report["violations"], "/")

    return records


def extract_drc_violations(report: dict[str, Any]) -> list[ViolationRecord]:
    """Extract non-excluded violation records from a KiCad 10 DRC JSON report."""
    records: list[ViolationRecord] = []
    for section in ("violations", "unconnected_items", "schematic_parity"):
        entries = report.get(section, [])
        if not isinstance(entries, list):
            continue
        for item in entries:
            if item.get("excluded", False):
                continue
            records.append(
                ViolationRecord(
                    category=section,
                    rule_type=str(item.get("type", section)),
                    severity=str(item.get("severity", "error")).lower(),
                    description=str(item.get("description", "")),
                )
            )
    return records


def count_error_violations(violations: Sequence[ViolationRecord]) -> int:
    """Count non-excluded violations whose severity is 'error'."""
    return sum(1 for item in violations if item.severity == "error")


def diff_new_error_violations(
    baseline: Sequence[ViolationRecord],
    post: Sequence[ViolationRecord],
) -> list[ViolationRecord]:
    """Return all error-severity violations present in `post` beyond `baseline`."""
    base_counts = Counter(item.signature() for item in baseline if item.severity == "error")
    post_errors = [item for item in post if item.severity == "error"]
    new_errors: list[ViolationRecord] = []
    for item in post_errors:
        sig = item.signature()
        if base_counts[sig] > 0:
            base_counts[sig] -= 1
        else:
            new_errors.append(item)
    return new_errors


class KiCadCliRunner:
    """Read-only wrapper around the KiCad 10 `kicad-cli` executable."""

    def __init__(
        self,
        *,
        kicad_cli_bin: str | None = None,
        timeout_s: float = 120.0,
        register_process: ProcessRegistrationCallback | None = None,
        kill_switch: KillSwitchSupervisor | None = None,
    ) -> None:
        self.kicad_cli_bin = kicad_cli_bin or os.environ.get("KICAD_PATH", "kicad-cli")
        self.timeout_s = timeout_s
        self.register_process = register_process
        self.kill_switch = kill_switch

    def resolve_binary(self) -> str:
        """Resolve the configured `kicad-cli` executable or raise `KiCadCliNotFoundError`."""
        candidate_path = Path(self.kicad_cli_bin)
        if candidate_path.is_file() and os.access(candidate_path, os.X_OK):
            return str(candidate_path.resolve())
        found = shutil.which(self.kicad_cli_bin)
        if found is None:
            raise KiCadCliNotFoundError(
                f"KiCad CLI binary '{self.kicad_cli_bin}' was not found on PATH."
            )
        return found

    def is_available(self) -> bool:
        """Return True if `kicad-cli` can be resolved and executed."""
        try:
            self.resolve_binary()
            return True
        except KiCadCliNotFoundError:
            return False

    def _run(
        self,
        args: Sequence[str],
        *,
        cwd: Path | None = None,
        run_id: str | None = None,
        allow_violation_exit: bool = False,
    ) -> SubprocessResult:
        binary = self.resolve_binary()
        result = run_isolated_subprocess(
            [binary, *args],
            cwd=cwd,
            timeout_s=self.timeout_s,
            register_process=self.register_process,
            kill_switch=self.kill_switch,
            run_id=run_id,
        )
        ok_codes = {0, KICAD_VIOLATIONS_EXIT_CODE} if allow_violation_exit else {0}
        if result.returncode not in ok_codes:
            raise KiCadCliError(
                f"kicad-cli exited with code {result.returncode}: {' '.join(result.command)}\n"
                f"stderr: {result.stderr.strip()}"
            )
        return result

    def version(self, *, run_id: str | None = None) -> str:
        """Return the installed `kicad-cli` version string."""
        res = self._run(["--version"], run_id=run_id)
        return res.stdout.strip()

    def export_netlist(
        self,
        schematic_path: Path,
        output_path: Path,
        *,
        run_id: str | None = None,
        netlist_format: str = "kicadsexpr",
    ) -> Path:
        """Export a read-only schematic netlist via `kicad-cli sch export netlist`."""
        output_path.parent.mkdir(parents=True, exist_ok=True)
        self._run(
            [
                "sch",
                "export",
                "netlist",
                "--format",
                netlist_format,
                "-o",
                str(output_path),
                str(schematic_path),
            ],
            cwd=schematic_path.parent,
            run_id=run_id,
        )
        if not output_path.is_file():
            raise KiCadCliError(f"Expected netlist output was not created: {output_path}")
        return output_path

    def export_bom(
        self,
        schematic_path: Path,
        output_path: Path,
        *,
        run_id: str | None = None,
    ) -> Path:
        """Export a read-only schematic BOM CSV via `kicad-cli sch export bom`."""
        output_path.parent.mkdir(parents=True, exist_ok=True)
        self._run(
            [
                "sch",
                "export",
                "bom",
                "-o",
                str(output_path),
                str(schematic_path),
            ],
            cwd=schematic_path.parent,
            run_id=run_id,
        )
        if not output_path.is_file():
            raise KiCadCliError(f"Expected BOM output was not created: {output_path}")
        return output_path

    def run_erc(
        self,
        schematic_path: Path,
        output_path: Path,
        *,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        """Run schematic ERC (`kicad-cli sch erc --format json`) and return parsed JSON."""
        output_path.parent.mkdir(parents=True, exist_ok=True)
        self._run(
            [
                "sch",
                "erc",
                "--format",
                "json",
                "--severity-all",
                "-o",
                str(output_path),
                str(schematic_path),
            ],
            cwd=schematic_path.parent,
            run_id=run_id,
            allow_violation_exit=True,
        )
        if not output_path.is_file():
            raise KiCadCliError(f"Expected ERC JSON report was not created: {output_path}")
        return json.loads(output_path.read_text(encoding="utf-8"))

    def run_drc(
        self,
        pcb_path: Path,
        output_path: Path,
        *,
        run_id: str | None = None,
        schematic_parity: bool = True,
    ) -> dict[str, Any]:
        """Run PCB DRC (`kicad-cli pcb drc --format json --schematic-parity`) and return JSON."""
        output_path.parent.mkdir(parents=True, exist_ok=True)
        args = ["pcb", "drc", "--format", "json", "--severity-all"]
        if schematic_parity:
            args.append("--schematic-parity")
        args.extend(["-o", str(output_path), str(pcb_path)])
        self._run(
            args,
            cwd=pcb_path.parent,
            run_id=run_id,
            allow_violation_exit=True,
        )
        if not output_path.is_file():
            raise KiCadCliError(f"Expected DRC JSON report was not created: {output_path}")
        return json.loads(output_path.read_text(encoding="utf-8"))

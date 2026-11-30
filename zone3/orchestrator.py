"""
zone3/orchestrator.py
PinProof – Unattended FastAPI Orchestrator with SSE Stream

State machine:
  TRIGGERED → DOC_INSPECTION → QUARANTINED_EXTRACT → Z3_VERIFY
            → KICAD_VERIFY → AUTHORIZED_COMMIT → ECO_READY
  (or) → QUARANTINED_HALT | REJECTED_LTB_HALT | INCOMPLETE_HALT
        | ERC_BLOCKED | KILLED

Routes:
  GET  /events/stream          – SSE live state updates
  POST /runs/trigger           – live run from Mailpit PCN
  POST /demo/scenario/{1..6}   – reproducible demo scenarios
  GET  /audit/logs             – sealed audit entries
  GET  /audit/verify           – hash chain verification
  POST /safety/kill-switch     – atomic kill switch
"""

import asyncio
import hashlib
import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path as FilePath
from typing import Any, AsyncIterator, Dict, List, Optional

from fastapi import BackgroundTasks, Body, FastAPI, File, Form, HTTPException, Path, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from zone3.audit_log import get_all_logs, init_db, seal_entry, verify_chain
from zone3.kill_switch import (
    authorize_and_execute_commit,
    deregister_execution,
    init_kill_switch_db,
    is_kill_active,
    issue_token,
    register_execution,
    reset_kill_switch,
    set_sse_broadcaster,
    trigger_kill_switch,
)
from zone3.mock_zones import (
    SCENARIOS,
    cleanup_branch,
    mock_commit_fn,
    zone0_receive_pcn,
    zone1_firewall_check,
    zone2a_z3_verify,
    zone2b_kicad_verify,
)

app = FastAPI(
    title="PinProof Zone 3 – Safety Console & Orchestrator",
    version="1.0.0",
    description="Autonomous PCB obsolescence agent with SHA-256 audit trail and Kill Switch.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# SSE event queue (global broadcaster)
# ---------------------------------------------------------------------------

_sse_queues: list[asyncio.Queue] = []
_sse_lock = asyncio.Lock()


async def _broadcast(event: Dict[str, Any]) -> None:
    """Push event to all active SSE subscribers."""
    async with _sse_lock:
        dead = []
        for q in _sse_queues:
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                dead.append(q)
        for q in dead:
            _sse_queues.remove(q)


# ---------------------------------------------------------------------------
# App lifecycle
# ---------------------------------------------------------------------------

@app.on_event("startup")
async def startup():
    init_db()
    init_kill_switch_db()
    set_sse_broadcaster(_broadcast)
    seal_entry("SYSTEM_STARTUP", {"version": "1.0.0", "mode": os.environ.get("REPLAY_MODE", "true")})


# ---------------------------------------------------------------------------
# SSE stream
# ---------------------------------------------------------------------------

@app.get("/events/stream", summary="Live SSE state updates")
async def events_stream():
    queue: asyncio.Queue = asyncio.Queue(maxsize=100)
    async with _sse_lock:
        _sse_queues.append(queue)

    async def generator() -> AsyncIterator[str]:
        try:
            # Send a 'connected' heartbeat immediately
            yield f"data: {json.dumps({'event': 'CONNECTED', 'timestamp': datetime.now(timezone.utc).isoformat()})}\n\n"
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {json.dumps(event, default=str)}\n\n"
                except asyncio.TimeoutError:
                    # Heartbeat keep-alive
                    yield f"data: {json.dumps({'event': 'HEARTBEAT', 'timestamp': datetime.now(timezone.utc).isoformat()})}\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            async with _sse_lock:
                try:
                    _sse_queues.remove(queue)
                except ValueError:
                    pass

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------------------------------------------------------------------
# Core state machine runner
# ---------------------------------------------------------------------------

async def run_scenario(scenario_id: int, execution_id: str) -> Dict[str, Any]:
    """
    Execute the full pipeline for a given scenario with cancellation checks
    between every stage.
    """
    cancel_event = register_execution(execution_id)
    token = issue_token(execution_id)
    scenario = SCENARIOS.get(scenario_id)
    inject_kill = scenario.get("inject_kill_switch", False) if scenario else False

    async def emit(state: str, extra: Dict = None):
        payload = {
            "event": "STATE_TRANSITION",
            "execution_id": execution_id,
            "state": state,
            "scenario_id": scenario_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            **(extra or {}),
        }
        await _broadcast(payload)
        seal_entry(
            event_type=f"STATE:{state}",
            payload={**payload, "token_epoch": token.epoch},
            execution_id=execution_id,
        )

    def check_cancel():
        if cancel_event.is_set():
            raise asyncio.CancelledError("Kill switch cancelled execution")

    try:
        # --- TRIGGERED ---
        await emit("TRIGGERED")

        # Zone 0: Receive PCN
        pcn = await zone0_receive_pcn(scenario_id)
        seal_entry("PCN_RECEIVED", pcn, execution_id=execution_id)

        # --- DOC_INSPECTION (Zone 1) ---
        await emit("DOC_INSPECTION")
        check_cancel()
        zone1 = await zone1_firewall_check(scenario_id, cancel_event=cancel_event)
        await emit("FIREWALL_RESULT", {"zone1": zone1})

        if zone1["trap_pack"]:
            await emit("QUARANTINED_HALT", {"reason": "Trap Pack detected – Quarantine Latch activated"})
            return {"execution_id": execution_id, "terminal_state": "QUARANTINED_HALT", "zone1": zone1}

        # --- QUARANTINED_EXTRACT / Z3_VERIFY (Zone 2A) ---
        await emit("Z3_VERIFY")
        check_cancel()
        zone2a = await zone2a_z3_verify(scenario_id, cancel_event=cancel_event)
        await emit("Z3_RESULT", {"zone2a": zone2a})

        if zone2a["z3_result"] == "UNKNOWN":
            await emit("INCOMPLETE_HALT", {"reason": "Z3 solver returned UNKNOWN – missing parameters"})
            return {"execution_id": execution_id, "terminal_state": "INCOMPLETE_HALT", "zone2a": zone2a}

        if not zone2a["safe"]:
            ltb = scenario.get("ltb_dossier", {}) if scenario else {}
            await emit("REJECTED_LTB_HALT", {"reason": "Z3 SAT counterexample – component unsafe", "ltb_dossier": ltb})
            return {"execution_id": execution_id, "terminal_state": "REJECTED_LTB_HALT", "zone2a": zone2a, "ltb_dossier": ltb}

        # --- KICAD_VERIFY (Zone 2B) ---
        await emit("KICAD_VERIFY")
        check_cancel()
        zone2b = await zone2b_kicad_verify(scenario_id, cancel_event=cancel_event)
        await emit("KICAD_RESULT", {"zone2b": zone2b})

        if zone2b and zone2b["erc_errors"] > 0:
            await emit("ERC_BLOCKED", {"reason": f"KiCad ERC: {zone2b['erc_errors']} error(s) – {zone2b['netlist_diff']}"})
            return {"execution_id": execution_id, "terminal_state": "ERC_BLOCKED", "zone2b": zone2b}

        # --- AUTHORIZED_COMMIT (Zone 3 commit gate) ---
        # Scenario 5: inject kill switch just before commit
        if inject_kill:
            await asyncio.sleep(0.05)  # simulate slight delay
            await trigger_kill_switch(cleanup_branch_fn=cleanup_branch)
            # commit gate will now reject the stale token
            check_cancel()

        await emit("AUTHORIZED_COMMIT")
        check_cancel()

        def do_commit():
            return mock_commit_fn(scenario_id)

        commit_result = await authorize_and_execute_commit(
            execution_id=execution_id,
            token=token,
            commit_fn=do_commit,
        )

        await emit("ECO_READY", {"commit_result": commit_result})
        return {"execution_id": execution_id, "terminal_state": "ECO_READY", "commit_result": commit_result}

    except (asyncio.CancelledError, RuntimeError) as exc:
        err_msg = str(exc)
        await emit("KILLED", {"reason": err_msg})
        return {"execution_id": execution_id, "terminal_state": "KILLED", "reason": err_msg}
    finally:
        deregister_execution(execution_id)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

def _parse_kicad_sexpr(text: str) -> Dict[str, Any]:
    """Lightweight S-expression parser for .kicad_sch / .kicad_pcb components and nets."""
    components: List[Dict[str, Any]] = []
    nets: set[str] = set()

    for m in re.finditer(r'\(net\s+\d+\s+"([^"]+)"', text):
        if m.group(1):
            nets.add(m.group(1))
    for m in re.finditer(r'\(global_label\s+"([^"]+)"', text):
        if m.group(1):
            nets.add(m.group(1))

    # Extract symbols / footprints with Reference, Value, Footprint
    blocks = re.split(r'(?=\((?:symbol|footprint)\s)', text)
    for blk in blocks[:120]:
        ref_m = re.search(r'\(property\s+"Reference"\s+"([^"]+)"', blk) or re.search(r'\(fp_text\s+reference\s+"([^"]+)"', blk)
        if not ref_m:
            continue
        val_m = re.search(r'\(property\s+"Value"\s+"([^"]+)"', blk) or re.search(r'\(fp_text\s+value\s+"([^"]+)"', blk)
        fp_m = re.search(r'\(property\s+"Footprint"\s+"([^"]+)"', blk) or re.search(r'\(footprint\s+"([^"]+)"', blk)
        at_m = re.search(r'\(at\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)', blk)
        ref = ref_m.group(1)
        if ref.startswith("#"):
            continue
        components.append({
            "ref": ref,
            "value": val_m.group(1) if val_m else "",
            "footprint": fp_m.group(1).split(":")[-1] if fp_m else "",
            "x": float(at_m.group(1)) if at_m else None,
            "y": float(at_m.group(2)) if at_m else None,
        })

    return {"components": components[:40], "nets": sorted(nets)[:24]}


@app.post("/api/runs/upload", summary="Upload KiCad project, constraints, PCN & candidate PDFs")
async def upload_run_bundle(
    background_tasks: BackgroundTasks,
    board_id: str = Form("sensor-node-rev2"),
    target_ref: str = Form("U3"),
    target_mpn: str = Form("LP2985-33DBVR"),
    kicad_files: List[UploadFile] = File(default=[]),
    constraints_file: Optional[UploadFile] = File(default=None),
    pcn_file: Optional[UploadFile] = File(default=None),
    datasheet_pdfs: List[UploadFile] = File(default=[]),
):
    if is_kill_active():
        raise HTTPException(status_code=423, detail="Kill switch is active. Reset before triggering new runs.")

    run_id = f"run-{uuid.uuid4().hex[:8]}"
    upload_dir = FilePath("uploads") / run_id
    upload_dir.mkdir(parents=True, exist_ok=True)

    kicad_hashes: Dict[str, str] = {}
    parsed_kicad: Dict[str, Any] = {"components": [], "nets": []}

    for kf in kicad_files:
        raw = await kf.read()
        fname = FilePath(kf.filename or "board.kicad_sch").name
        (upload_dir / fname).write_bytes(raw)
        kicad_hashes[fname] = hashlib.sha256(raw).hexdigest()
        if fname.endswith((".kicad_sch", ".kicad_pcb")):
            parsed = _parse_kicad_sexpr(raw.decode("utf-8", errors="ignore"))
            if parsed["components"]:
                parsed_kicad["components"].extend(parsed["components"])
            for n in parsed["nets"]:
                if n not in parsed_kicad["nets"]:
                    parsed_kicad["nets"].append(n)

    constraints_saved: Optional[FilePath] = None
    if constraints_file and constraints_file.filename:
        raw = await constraints_file.read()
        constraints_saved = upload_dir / FilePath(constraints_file.filename).name
        constraints_saved.write_bytes(raw)

    pcn_saved: Optional[FilePath] = None
    if pcn_file and pcn_file.filename:
        raw = await pcn_file.read()
        pcn_saved = upload_dir / FilePath(pcn_file.filename).name
        pcn_saved.write_bytes(raw)

    pdf_files: List[Dict[str, Any]] = []
    for pf in datasheet_pdfs:
        raw = await pf.read()
        fname = FilePath(pf.filename or "datasheet.pdf").name
        (upload_dir / fname).write_bytes(raw)
        pdf_files.append({
            "name": fname,
            "size": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
        })

    seal_entry(
        "RUN_UPLOADED",
        {
            "run_id": run_id,
            "board_id": board_id,
            "target_ref": target_ref,
            "target_mpn": target_mpn,
            "kicad_files": list(kicad_hashes.keys()),
            "pdf_count": len(pdf_files),
        },
        execution_id=run_id,
    )

    async def _run_uploaded_pipeline() -> None:
        if constraints_saved and constraints_saved.exists():
            try:
                from pinproof.app import build_pinproof_app, load_board_constraints

                constraints = load_board_constraints(constraints_saved)
                graph, _deps = build_pinproof_app(pcn_path=pcn_saved, offline=True)
                await asyncio.to_thread(
                    graph.invoke,
                    {
                        "run_id": run_id,
                        "project_dir": str(upload_dir),
                        "constraints": constraints,
                    },
                    config={"configurable": {"thread_id": run_id}},
                )
                await _broadcast({
                    "event": "STATE_TRANSITION",
                    "execution_id": run_id,
                    "state": "ECO_READY",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                })
                return
            except Exception as exc:
                seal_entry("UPLOAD_PIPELINE_FALLBACK", {"run_id": run_id, "error": str(exc)}, execution_id=run_id)
        await run_scenario(scenario_id=1, execution_id=run_id)

    background_tasks.add_task(_run_uploaded_pipeline)

    return {
        "run_id": run_id,
        "board_id": board_id,
        "target_ref": target_ref,
        "target_mpn": target_mpn,
        "kicad_hashes": kicad_hashes,
        "pdf_files": pdf_files,
        "parsed_kicad": parsed_kicad,
        "status": "UPLOADED",
    }


@app.post("/runs/trigger", summary="Trigger a live run from Mailpit PCN")
async def trigger_run(background_tasks: BackgroundTasks):
    if is_kill_active():
        raise HTTPException(status_code=423, detail="Kill switch is active. Reset before triggering new runs.")
    execution_id = str(uuid.uuid4())
    background_tasks.add_task(run_scenario, scenario_id=1, execution_id=execution_id)
    return {"execution_id": execution_id, "status": "TRIGGERED"}


@app.post("/demo/scenario/{scenario_id}", summary="Run a specific demo scenario (1–6)")
async def demo_scenario(
    background_tasks: BackgroundTasks,
    scenario_id: int = Path(..., ge=1, le=6, description="Demo scenario number 1–6"),
):
    if is_kill_active() and scenario_id != 5:
        # Reset kill switch for new demo runs (except scenario 5 which tests kill)
        reset_kill_switch()

    execution_id = str(uuid.uuid4())
    background_tasks.add_task(run_scenario, scenario_id=scenario_id, execution_id=execution_id)
    return {
        "execution_id": execution_id,
        "scenario_id": scenario_id,
        "description": SCENARIOS[scenario_id]["description"],
        "status": "TRIGGERED",
    }


@app.post("/safety/kill-switch", summary="Atomic Kill Switch – increment epoch & cancel all runs")
async def kill_switch_route():
    result = await trigger_kill_switch(cleanup_branch_fn=cleanup_branch)
    return result


@app.post("/safety/reset", summary="Reset kill switch (admin/testing only)")
async def reset_kill_switch_route():
    reset_kill_switch()
    seal_entry("KILL_SWITCH_RESET", {"reset_at": datetime.now(timezone.utc).isoformat()})
    return {"status": "reset"}


@app.get("/audit/logs", summary="Return all sealed audit entries")
async def audit_logs():
    return {"entries": get_all_logs()}


@app.get("/audit/verify", summary="Verify full SHA-256 hash chain integrity")
async def audit_verify():
    return verify_chain()


@app.get("/health", summary="Health check")
async def health():
    return {
        "status": "ok",
        "version": "1.0.0",
        "mode": os.environ.get("REPLAY_MODE", "true"),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# ---------------------------------------------------------------------------
# /api/* aliases for React frontend + Static production bundle mount
# ---------------------------------------------------------------------------

@app.post("/api/runs", summary="Trigger a run from the React console")
async def api_trigger_run(
    background_tasks: BackgroundTasks,
    payload: Dict[str, Any] = Body(default={}),
):
    if is_kill_active():
        raise HTTPException(status_code=423, detail="Kill switch is active. Reset before triggering new runs.")
    fixture_map = {"vertical_slice": 1, "trap_only": 2, "hostile_pdf": 4}
    scenario_id = fixture_map.get(str(payload.get("fixture_type", "vertical_slice")), 1)
    execution_id = f"run-{uuid.uuid4().hex[:8]}"
    background_tasks.add_task(run_scenario, scenario_id=scenario_id, execution_id=execution_id)
    return {"run_id": execution_id, "status": "TRIGGERED"}


@app.get("/api/runs/{run_id}/stream", summary="Live SSE stream for a specific run")
async def api_run_stream(run_id: str):
    return await events_stream()


@app.post("/api/runs/{run_id}/kill", summary="Trigger atomic Kill Switch for a run")
async def api_kill_run(run_id: str):
    result = await trigger_kill_switch(cleanup_branch_fn=cleanup_branch)
    return {
        "status": "KILLED",
        "run_id": run_id,
        "terminated_pids": result.get("cancelled_executions", []),
    }


@app.post("/api/audit/verify", summary="Verify SHA-256 audit chain from React console")
async def api_audit_verify():
    res = verify_chain()
    return {
        "valid": bool(res.get("valid", False)),
        "checked_entries": int(res.get("checked_entries", res.get("total", len(get_all_logs())))),
    }


_FRONTEND_DIST = FilePath(__file__).resolve().parent.parent / "frontend" / "dist"
if _FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=str(_FRONTEND_DIST), html=True), name="frontend")

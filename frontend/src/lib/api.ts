import type { AuditEvent } from "../types/pinproof";

const API_BASE = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "") ?? "";

export function hasBackendConfigured(): boolean {
  return (
    Boolean(API_BASE) ||
    window.location.hostname === "127.0.0.1" ||
    window.location.hostname === "localhost" ||
    (window.location.protocol.startsWith("http") && window.location.port !== "5173")
  );
}

export function connectRunStream(
  runId: string,
  onEvent: (event: AuditEvent) => void,
  onError?: (err: Event) => void
): EventSource {
  const url = `${API_BASE}/api/runs/${encodeURIComponent(runId)}/stream`;
  const source = new EventSource(url);
  source.onmessage = (msg) => {
    try {
      const parsed = JSON.parse(msg.data) as AuditEvent;
      onEvent(parsed);
    } catch {
      // Ignore heartbeat / non-JSON SSE frames
    }
  };
  if (onError) {
    source.onerror = onError;
  }
  return source;
}

export async function triggerRun(
  fixtureType: "vertical_slice" | "trap_only" | "hostile_pdf"
): Promise<{ run_id: string }> {
  const resp = await fetch(`${API_BASE}/api/runs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ fixture_type: fixtureType }),
  });
  if (!resp.ok) {
    throw new Error(`POST /api/runs failed (${resp.status})`);
  }
  return (await resp.json()) as { run_id: string };
}

export async function triggerKillSwitch(
  runId: string
): Promise<{ status: string; terminated_pids?: number[] }> {
  const resp = await fetch(`${API_BASE}/api/runs/${encodeURIComponent(runId)}/kill`, {
    method: "POST",
  });
  if (!resp.ok) {
    throw new Error(`POST /api/runs/${runId}/kill failed (${resp.status})`);
  }
  return (await resp.json()) as { status: string; terminated_pids?: number[] };
}

export interface UploadRunResponse {
  run_id: string;
  board_id: string;
  target_ref: string;
  target_mpn: string;
  kicad_hashes: Record<string, string>;
  pdf_files: Array<{ name: string; size: number; sha256: string }>;
  parsed_kicad: {
    components: Array<{
      ref: string;
      value: string;
      footprint: string;
      x?: number;
      y?: number;
    }>;
    nets: string[];
  };
  status: string;
}

export async function uploadRunBundle(formData: FormData): Promise<UploadRunResponse> {
  const resp = await fetch(`${API_BASE}/api/runs/upload`, {
    method: "POST",
    body: formData,
  });
  if (!resp.ok) {
    throw new Error(`POST /api/runs/upload failed (${resp.status})`);
  }
  return (await resp.json()) as UploadRunResponse;
}

export async function verifyAuditChain(
  runId: string
): Promise<{ valid: boolean; checked_entries: number }> {
  const resp = await fetch(`${API_BASE}/api/audit/verify`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ run_id: runId }),
  });
  if (!resp.ok) {
    throw new Error(`POST /api/audit/verify failed (${resp.status})`);
  }
  return (await resp.json()) as { valid: boolean; checked_entries: number };
}

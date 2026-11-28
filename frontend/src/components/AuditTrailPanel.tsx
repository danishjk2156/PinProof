import * as ScrollArea from "@radix-ui/react-scroll-area";
import { ShieldCheck } from "lucide-react";
import type { AuditEvent } from "../types/pinproof";

interface AuditTrailPanelProps {
  events: AuditEvent[];
  chainVerified: boolean | null;
  onVerifyChain: () => void;
}

export function AuditTrailPanel({
  events,
  chainVerified,
  onVerifyChain,
}: AuditTrailPanelProps) {
  return (
    <div className="bg-[#111827] border border-[#1F2937] rounded-lg flex flex-col min-h-0 overflow-hidden">
      <div className="px-4 py-2.5 border-b border-[#1F2937] flex items-center justify-between shrink-0">
        <div className="flex items-center gap-2">
          <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
          <span className="text-xs font-bold uppercase tracking-wider text-[#F8FAFC]">
            Tamper-Evident Audit Feed (JSONL)
          </span>
        </div>

        <button
          type="button"
          onClick={onVerifyChain}
          className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded text-[11px] font-semibold border cursor-pointer ${
            chainVerified === true
              ? "bg-emerald-500/15 border-emerald-500/40 text-emerald-400"
              : chainVerified === false
              ? "bg-red-500/15 border-red-500/40 text-red-400"
              : "bg-[#182235] border-[#374151] text-[#F8FAFC] hover:bg-[#1F2937]"
          }`}
        >
          <ShieldCheck className="w-3 h-3" />
          {chainVerified === true
            ? `Chain Valid (${events.length} entries)`
            : chainVerified === false
            ? "Tamper Detected"
            : "Verify Audit Chain"}
        </button>
      </div>

      <ScrollArea.Root className="flex-1 min-h-0 overflow-hidden">
        <ScrollArea.Viewport className="w-full h-full p-3">
          <div className="space-y-1.5">
            {events.map((ev) => (
              <div
                key={ev.seq}
                className={`bg-[#0B0F19] border rounded px-2.5 py-1.5 flex items-center justify-between gap-2 font-mono text-[11px] ${
                  chainVerified ? "border-emerald-500/35" : "border-[#1F2937]"
                }`}
              >
                <div className="flex items-center gap-2 min-w-0">
                  <span className="text-[#64748B] font-bold">#{ev.seq}</span>
                  <span
                    className={`px-1.5 py-0.5 rounded text-[9.5px] font-bold ${
                      ev.policy_decision === "ALLOW"
                        ? "bg-emerald-500/15 text-emerald-400"
                        : ev.policy_decision === "DENY"
                        ? "bg-red-500/15 text-red-400"
                        : "bg-amber-500/15 text-amber-400"
                    }`}
                  >
                    {ev.policy_decision}
                  </span>
                  <span className="text-[#F8FAFC] font-semibold shrink-0">{ev.stage}</span>
                  <span className="text-[#94A3B8] truncate">{ev.details}</span>
                </div>
                <span className="text-emerald-400 shrink-0 text-[10px]">
                  {ev.entry_hash.slice(0, 12)}…
                </span>
              </div>
            ))}
          </div>
        </ScrollArea.Viewport>
      </ScrollArea.Root>
    </div>
  );
}

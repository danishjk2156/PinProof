import { CheckCircle2, Download, GitBranch, ShieldAlert } from "lucide-react";
import { useState } from "react";
import type { EcoStagingData } from "../types/pinproof";

interface EcoStagingPanelProps {
  eco: EcoStagingData;
  halted: boolean;
}

export function EcoStagingPanel({ eco, halted }: EcoStagingPanelProps) {
  const [approvedLocal, setApprovedLocal] = useState(false);

  const handleDownload = () => {
    const blob = new Blob([JSON.stringify(eco, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "pinproof-eco-bundle.json";
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="bg-[#111827] border border-[#1F2937] rounded-lg flex flex-col min-h-0 overflow-hidden">
      <div className="px-4 py-2.5 border-b border-[#1F2937] flex items-center justify-between shrink-0">
        <div className="flex items-center gap-2">
          <GitBranch className="w-3.5 h-3.5 text-emerald-400" />
          <span className="text-xs font-bold uppercase tracking-wider text-[#F8FAFC]">
            Local ECO Staging (Pending Approval)
          </span>
        </div>
        <span className="font-mono text-[11px] text-emerald-400 bg-emerald-500/10 border border-emerald-500/30 px-2 py-0.5 rounded">
          {halted ? "ROLLED_BACK" : eco.branch_name}
        </span>
      </div>

      <div className="p-3 flex flex-col gap-2.5 overflow-y-auto flex-1">
        {halted ? (
          <div className="bg-red-500/10 border border-red-500/40 rounded p-3 text-xs text-red-300 flex items-center gap-2">
            <ShieldAlert className="w-4 h-4 shrink-0" />
            <span>
              Kill Switch activated: staging worktree deleted, post-kill writes blocked, original
              KiCad project verified byte-identical.
            </span>
          </div>
        ) : (
          <>
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="font-mono text-[10.5px] text-[#94A3B8] bg-[#0B0F19] border border-[#1F2937] px-2 py-0.5 rounded">
                  {eco.worktree_path}
                </span>
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-bold bg-emerald-500/15 text-emerald-400 border border-emerald-500/35">
                  <CheckCircle2 className="w-3 h-3" /> Netlist Identical
                </span>
                <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-emerald-500/15 text-emerald-400 border border-emerald-500/35">
                  {eco.new_erc_errors} New ERC Errors
                </span>
                <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-emerald-500/15 text-emerald-400 border border-emerald-500/35">
                  {eco.new_drc_errors} New DRC Errors
                </span>
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={handleDownload}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded text-[11px] font-semibold bg-[#182235] border border-[#374151] text-[#F8FAFC] hover:bg-[#1F2937] cursor-pointer"
                >
                  <Download className="w-3 h-3" /> Download ECO Bundle
                </button>
                <button
                  type="button"
                  onClick={() => setApprovedLocal(true)}
                  className={`inline-flex items-center gap-1 px-2.5 py-1 rounded text-[11px] font-semibold border cursor-pointer ${
                    approvedLocal
                      ? "bg-emerald-500/20 border-emerald-500/50 text-emerald-300"
                      : "bg-[#0B0F19] border-[#374151] text-[#94A3B8] hover:text-[#F8FAFC]"
                  }`}
                >
                  {approvedLocal ? "Ready for Human Merge ✓" : "Mark Ready for Human Merge (No Auto-Push)"}
                </button>
              </div>
            </div>

            <pre className="bg-[#0B0F19] border border-[#1F2937] rounded p-2.5 font-mono text-[10.5px] leading-relaxed overflow-x-auto">
              {eco.unified_diff.split("\n").map((line, i) => {
                const cls = line.startsWith("+")
                  ? "text-emerald-400 bg-emerald-500/10 block"
                  : line.startsWith("-")
                  ? "text-red-400 bg-red-500/10 block"
                  : "text-[#94A3B8] block";
                return (
                  <span key={i} className={cls}>
                    {line}
                  </span>
                );
              })}
            </pre>
          </>
        )}
      </div>
    </div>
  );
}

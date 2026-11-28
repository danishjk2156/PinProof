import * as Dialog from "@radix-ui/react-dialog";
import {
  Activity,
  Lock,
  OctagonAlert,
  Play,
  Search,
  ShieldCheck,
  Upload,
  X,
} from "lucide-react";
import { useState } from "react";
import type { KillSwitchReport } from "../types/pinproof";

interface SafetyHeaderProps {
  runId: string;
  boardId: string;
  targetRef: string;
  demoMode: boolean;
  onToggleMode: (demo: boolean) => void;
  wireframeMode: boolean;
  onToggleWireframe: () => void;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  policyViolations: number;
  halted: boolean;
  killReport: KillSwitchReport | null;
  kicadHashes: Record<string, string>;
  onPlayDemo: () => void;
  onOpenUpload: () => void;
  onTriggerKillSwitch: () => void;
  isSimulating: boolean;
}

export function SafetyHeader({
  runId,
  boardId,
  targetRef,
  demoMode,
  onToggleMode,
  wireframeMode,
  onToggleWireframe,
  searchQuery,
  onSearchChange,
  policyViolations,
  halted,
  killReport,
  kicadHashes,
  onPlayDemo,
  onOpenUpload,
  onTriggerKillSwitch,
  isSimulating,
}: SafetyHeaderProps) {
  const [hashesOpen, setHashesOpen] = useState(false);

  return (
    <header className="h-14 w-full bg-[#090F0D] border-b border-[#1B2A23] px-4 flex items-center justify-between gap-3 shrink-0">
      {/* Left: Brand, Search Bar */}
      <div className="flex items-center gap-3 min-w-0">
        <div className="flex items-center gap-2 shrink-0">
          <div className="w-7 h-7 rounded-lg bg-emerald-500/15 border border-emerald-500/40 text-emerald-400 flex items-center justify-center font-mono font-bold text-xs">
            PP
          </div>
          <span className="font-bold text-sm tracking-tight text-[#F8FAFC]">PinProof</span>
          <span className="font-mono text-[10.5px] text-[#94A3B8] bg-[#0C1310] border border-[#1B2A23] px-2 py-0.5 rounded">
            {boardId} · {targetRef}
          </span>
        </div>

        <div className="relative w-56 hidden md:block">
          <Search className="w-3.5 h-3.5 text-[#64748B] absolute left-2.5 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="Filter rules, MPNs..."
            className="w-full bg-[#0C1310] border border-[#1B2A23] rounded-lg pl-8 pr-3 py-1.5 text-xs text-[#F8FAFC] placeholder:text-[#64748B] focus:outline-none focus:border-emerald-500/50"
          />
        </div>
      </div>

      {/* Center: Integrity, Mode & Policy Gate */}
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={() => onToggleMode(!demoMode)}
          className={`text-[11px] font-medium px-2.5 py-1 rounded-full border transition-colors cursor-pointer ${
            demoMode
              ? "bg-amber-500/10 border-amber-500/35 text-amber-400 hover:bg-amber-500/20"
              : "bg-emerald-500/10 border-emerald-500/35 text-emerald-400 hover:bg-emerald-500/20"
          }`}
        >
          {demoMode ? "Demo Simulator" : "Live FastAPI SSE"}
        </button>

        <Dialog.Root open={hashesOpen} onOpenChange={setHashesOpen}>
          <Dialog.Trigger asChild>
            <button
              type="button"
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-semibold bg-emerald-500/10 border border-emerald-500/30 text-emerald-400 hover:bg-emerald-500/20 cursor-pointer"
            >
              <Lock className="w-3 h-3" />
              SHA-256: LOCKED
            </button>
          </Dialog.Trigger>
          <Dialog.Portal>
            <Dialog.Overlay className="fixed inset-0 bg-black/75 z-40" />
            <Dialog.Content className="fixed left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 w-[560px] max-w-[92vw] bg-[#0C1310] border border-[#1B2A23] rounded-xl p-5 z-50">
              <div className="flex items-center justify-between mb-3">
                <Dialog.Title className="text-sm font-bold text-[#F8FAFC] flex items-center gap-2">
                  <ShieldCheck className="w-4 h-4 text-emerald-400" />
                  Original KiCad 10 Project SHA-256 Baseline ({runId})
                </Dialog.Title>
                <Dialog.Close className="text-[#94A3B8] hover:text-[#F8FAFC] cursor-pointer">
                  <X className="w-4 h-4" />
                </Dialog.Close>
              </div>
              <div className="space-y-2">
                {Object.entries(kicadHashes).map(([file, hash]) => (
                  <div
                    key={file}
                    className="bg-[#050A08] border border-[#1B2A23] rounded-lg p-2.5 flex flex-col gap-1"
                  >
                    <span className="font-mono text-xs font-semibold text-[#F8FAFC]">{file}</span>
                    <span className="font-mono text-[11px] text-emerald-400 break-all">{hash}</span>
                  </div>
                ))}
              </div>
            </Dialog.Content>
          </Dialog.Portal>
        </Dialog.Root>

        <span className="hidden xl:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-medium bg-[#0C1310] border border-[#1B2A23] text-[#94A3B8]">
          <Activity className="w-3 h-3 text-emerald-400" />
          Policy: <strong className="text-[#F8FAFC]">{policyViolations} Violations</strong>
        </span>
      </div>

      {/* Right: Wireframe Mode + Play Demo + Kill Switch */}
      <div className="flex items-center gap-2 shrink-0">
        <button
          type="button"
          onClick={onToggleWireframe}
          className="px-2.5 py-1.5 rounded-lg text-[11px] font-semibold bg-[#0C1310] border border-[#2C473B] text-[#94A3B8] hover:text-[#F8FAFC] cursor-pointer"
        >
          {wireframeMode ? "AgentOS Dark" : "Wireframe Mode"}
        </button>

        <button
          type="button"
          onClick={onOpenUpload}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-[#0C1310] border border-emerald-500/35 text-emerald-300 hover:bg-emerald-500/15 cursor-pointer"
        >
          <Upload className="w-3.5 h-3.5" />
          Upload Run
        </button>

        <button
          type="button"
          onClick={onPlayDemo}
          disabled={isSimulating}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-emerald-500/15 border border-emerald-500/40 text-emerald-300 hover:bg-emerald-500/25 disabled:opacity-50 cursor-pointer"
        >
          <Play className="w-3.5 h-3.5" />
          {isSimulating ? "Running..." : "+ Replay"}
        </button>

        <button
          type="button"
          onClick={onTriggerKillSwitch}
          disabled={halted}
          className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-bold tracking-wide border transition-colors cursor-pointer ${
            halted
              ? "bg-red-500 text-white border-red-400"
              : "bg-red-500/15 text-red-400 border-red-500/50 hover:bg-red-500 hover:text-white"
          }`}
        >
          <OctagonAlert className="w-3.5 h-3.5" />
          {killReport ? "HALTED" : "KILL SWITCH"}
        </button>
      </div>
    </header>
  );
}

import { AlertTriangle, Check, Loader2, OctagonX } from "lucide-react";
import type { PipelineStage } from "../types/pinproof";

interface PipelineStepperProps {
  stages: PipelineStage[];
}

export function PipelineStepper({ stages }: PipelineStepperProps) {
  return (
    <div className="bg-[#111827] border border-[#1F2937] rounded-lg px-4 py-2.5 flex items-center justify-between gap-2 overflow-x-auto shrink-0">
      {stages.map((stage, idx) => {
        const isDone = stage.status === "done";
        const isActive = stage.status === "active";
        const isHalted = stage.status === "halted";
        const isError = stage.status === "error";

        return (
          <div key={stage.id} className="flex items-center gap-2 shrink-0">
            <div
              className={`flex items-center gap-2 px-3 py-1.5 rounded-md border text-xs font-semibold transition-colors ${
                isDone
                  ? "bg-emerald-500/10 border-emerald-500/35 text-emerald-400"
                  : isActive
                  ? "bg-blue-500/15 border-blue-500/50 text-blue-300"
                  : isHalted || isError
                  ? "bg-red-500/15 border-red-500/50 text-red-400"
                  : "bg-[#0B0F19] border-[#1F2937] text-[#94A3B8]"
              }`}
            >
              {isDone && <Check className="w-3.5 h-3.5" />}
              {isActive && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              {isHalted && <OctagonX className="w-3.5 h-3.5" />}
              {isError && <AlertTriangle className="w-3.5 h-3.5" />}
              <span>{stage.label}</span>
            </div>
            {idx < stages.length - 1 && (
              <span className="text-[#475569] font-mono text-xs">→</span>
            )}
          </div>
        );
      })}
    </div>
  );
}

import { CheckCircle2, ChevronLeft, ChevronRight, Play, Terminal } from "lucide-react";
import { useEffect, useState } from "react";
import type { StepTrace } from "../types/pinproof";

interface StepTraceInspectorProps {
  traces: StepTrace[];
  runId: string;
}

function badgeTone(status: string): string {
  if (status.includes("PASS") || status.includes("LOCKED") || status.includes("CONSISTENT") || status.includes("PENDING") || status.includes("VERIFIED")) {
    return "bg-emerald-500/15 border-emerald-500/40 text-emerald-300";
  }
  if (status.includes("REJECT") || status.includes("KILL")) {
    return "bg-red-500/15 border-red-500/40 text-red-300";
  }
  return "bg-amber-500/15 border-amber-500/40 text-amber-300";
}

export function StepTraceInspector({ traces, runId }: StepTraceInspectorProps) {
  const [activeIdx, setActiveIdx] = useState(0);
  const [autoPlaying, setAutoPlaying] = useState(false);

  const current = traces[activeIdx] ?? traces[0];

  useEffect(() => {
    if (!autoPlaying) return;
    const id = window.setInterval(() => {
      setActiveIdx((prev) => {
        if (prev + 1 >= traces.length) {
          setAutoPlaying(false);
          return prev;
        }
        return prev + 1;
      });
    }, 1800);
    return () => window.clearInterval(id);
  }, [autoPlaying, traces.length]);

  if (!current) return null;

  return (
    <div className="bg-[#0C1310] border border-[#1B2A23] rounded-xl overflow-hidden flex flex-col">
      {/* Header Controls */}
      <div className="px-4 py-2.5 border-b border-[#1B2A23] flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Terminal className="w-4 h-4 text-emerald-400" />
          <span className="text-xs font-bold uppercase tracking-wider text-[#F8FAFC]">
            Step-by-Step Feature Input → Output Trace
          </span>
          <span className="font-mono text-[10.5px] px-2 py-0.5 rounded bg-[#050A08] border border-[#1B2A23] text-[#94A3B8]">
            {runId} · {traces.length} Steps (F1–F9)
          </span>
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => {
              setAutoPlaying(false);
              setActiveIdx((i) => Math.max(0, i - 1));
            }}
            disabled={activeIdx === 0}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-medium bg-[#050A08] border border-[#1B2A23] text-[#94A3B8] hover:text-[#F8FAFC] disabled:opacity-40 cursor-pointer"
          >
            <ChevronLeft className="w-3.5 h-3.5" />
            Prev
          </button>
          <button
            type="button"
            onClick={() => {
              setAutoPlaying(false);
              setActiveIdx((i) => Math.min(traces.length - 1, i + 1));
            }}
            disabled={activeIdx === traces.length - 1}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-medium bg-[#050A08] border border-[#1B2A23] text-[#94A3B8] hover:text-[#F8FAFC] disabled:opacity-40 cursor-pointer"
          >
            Next
            <ChevronRight className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={() => {
              setActiveIdx(0);
              setAutoPlaying(true);
            }}
            className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg text-[11px] font-semibold bg-emerald-500/15 border border-emerald-500/40 text-emerald-300 hover:bg-emerald-500/25 cursor-pointer"
          >
            <Play className="w-3 h-3" />
            {autoPlaying ? "Playing Steps..." : "Play All 7 Steps"}
          </button>
        </div>
      </div>

      {/* Main Split: Features & Workflow List (Left) + Active Step Input/Output (Right) */}
      <div className="grid grid-cols-1 lg:grid-cols-12">
        {/* Left: Product Features & Workflow */}
        <div className="lg:col-span-4 border-b lg:border-b-0 lg:border-r border-[#1B2A23] p-3 space-y-1.5 bg-[#090F0D]">
          <div className="text-[10px] font-bold uppercase tracking-wider text-[#64748B] px-1.5 mb-1">
            Product Features & Workflow
          </div>
          {traces.map((st, idx) => {
            const isActive = idx === activeIdx;
            const isDone = idx < activeIdx;
            return (
              <button
                key={st.step_number}
                type="button"
                onClick={() => {
                  setAutoPlaying(false);
                  setActiveIdx(idx);
                }}
                className={`w-full text-left px-2.5 py-2 rounded-lg border transition-colors cursor-pointer ${
                  isActive
                    ? "bg-emerald-500/12 border-emerald-500/45 text-[#F8FAFC]"
                    : "bg-[#050A08] border-[#1B2A23] text-[#94A3B8] hover:border-[#2C473B]"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold flex items-center gap-1.5">
                    {isDone ? (
                      <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                    ) : (
                      <span className="font-mono text-[10px] text-emerald-400">[{isActive ? "▶" : " "}]</span>
                    )}
                    Step {st.step_number}: {st.step_name}
                  </span>
                  <span className={`font-mono text-[9.5px] px-1.5 py-0.5 rounded border ${badgeTone(st.verdict_or_status)}`}>
                    {st.verdict_or_status}
                  </span>
                </div>
                <div className="mt-1 flex flex-wrap gap-1 pl-5">
                  {st.feature_ids.map((fid, fIdx) => (
                    <span
                      key={fid}
                      className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-[#0C1310] border border-[#1B2A23] text-emerald-300"
                    >
                      {fid}: {st.feature_names[fIdx]}
                    </span>
                  ))}
                </div>
              </button>
            );
          })}
        </div>

        {/* Right: Active Step Input & Output JSON */}
        <div className="lg:col-span-8 p-4 space-y-3 bg-[#050A08]">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="text-xs font-bold text-[#F8FAFC]">
                Step {current.step_number} Inspector — {current.step_name}
              </div>
              <div className="font-mono text-[11px] text-[#64748B]">
                Module: {current.module_path} · {current.duration_ms.toFixed(1)} ms
              </div>
            </div>
            <span className={`font-mono text-[11px] font-bold px-2.5 py-1 rounded border ${badgeTone(current.verdict_or_status)}`}>
              {current.verdict_or_status}
            </span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div className="bg-[#0C1310] border border-[#1B2A23] rounded-lg p-3 flex flex-col">
              <div className="text-[10.5px] font-bold uppercase tracking-wider text-amber-400 mb-2">
                ▶ INPUT PAYLOAD
              </div>
              <pre className="font-mono text-[11px] text-[#E2E8F0] overflow-x-auto leading-relaxed whitespace-pre-wrap">
                {JSON.stringify(current.input_payload, null, 2)}
              </pre>
            </div>

            <div className="bg-[#0C1310] border border-emerald-500/30 rounded-lg p-3 flex flex-col">
              <div className="text-[10.5px] font-bold uppercase tracking-wider text-emerald-400 mb-2">
                ▶ OUTPUT PAYLOAD
              </div>
              <pre className="font-mono text-[11px] text-emerald-200 overflow-x-auto leading-relaxed whitespace-pre-wrap">
                {JSON.stringify(current.output_payload, null, 2)}
              </pre>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

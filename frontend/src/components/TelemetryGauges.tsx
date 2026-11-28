import { ShieldCheck } from "lucide-react";
import type { CandidateSpec, VerificationResult } from "../types/pinproof";

interface TelemetryGaugesProps {
  elapsedSeconds: number;
  selectedCandidate: CandidateSpec | undefined;
  verification: VerificationResult | undefined;
  completedStages: number;
  halted: boolean;
  onSelectRuleIndex?: (idx: number) => void;
  selectedRuleId?: string;
}

function SemiGauge({
  label,
  tag,
  subLeft,
  subRight,
  percent,
  valueText,
  strokeColor,
}: {
  label: string;
  tag: string;
  subLeft: string;
  subRight: string;
  percent: number;
  valueText: string;
  strokeColor: string;
}) {
  const radius = 52;
  const circumference = Math.PI * radius;
  const clamped = Math.max(0, Math.min(100, percent));
  const offset = circumference - (clamped / 100) * circumference;

  return (
    <div className="bg-[#0C1310] border border-[#1B2A23] rounded-xl p-3 flex flex-col justify-between shadow-[0_8px_28px_rgba(0,0,0,0.35)]">
      <div className="flex items-center justify-between mb-1">
        <span className="text-xs font-semibold text-[#E2E8F0]">{label}</span>
        <span className="font-mono text-[9.5px] uppercase px-1.5 py-0.5 rounded border border-dashed border-[#2C473B] text-[#94A3B8]">
          {tag}
        </span>
      </div>
      <div className="flex items-center justify-between text-[10px] text-[#64748B] font-mono mb-1">
        <span>{subLeft}</span>
        <span>{subRight}</span>
      </div>
      <div className="relative flex flex-col items-center justify-end pt-1">
        <svg viewBox="0 0 128 70" className="w-36 h-20 overflow-visible">
          <path
            d="M 12 64 A 52 52 0 0 1 116 64"
            fill="none"
            stroke="#14201B"
            strokeWidth="7"
            strokeLinecap="round"
          />
          <path
            d="M 12 64 A 52 52 0 0 1 116 64"
            fill="none"
            stroke={strokeColor}
            strokeWidth="7"
            strokeLinecap="round"
            strokeDasharray={circumference}
            strokeDashoffset={offset}
            style={{ filter: `drop-shadow(0 0 6px ${strokeColor}66)` }}
            className="transition-all duration-500"
          />
        </svg>
        <div className="absolute bottom-1 font-mono text-lg font-bold tracking-tight text-[#F8FAFC]">
          {valueText}
        </div>
      </div>
    </div>
  );
}

export function TelemetryGauges({
  elapsedSeconds,
  selectedCandidate,
  verification,
  completedStages,
  halted,
  onSelectRuleIndex,
  selectedRuleId,
}: TelemetryGaugesProps) {
  const rules = verification?.rules ?? [];
  const totalRules = rules.length || 1;
  const passCount = rules.filter((r) => r.status === "BOUNDED_PASS").length;
  const rejectCount = rules.filter((r) => r.status === "REJECT").length;
  const incCount = totalRules - passCount - rejectCount;
  const guaranteedCount = selectedCandidate
    ? Object.values(selectedCandidate.parameters).filter(
        (p) => p.evidence_status === "GUARANTEED_BOUND"
      ).length
    : 0;
  const totalParams = selectedCandidate
    ? Math.max(1, Object.keys(selectedCandidate.parameters).length)
    : 1;

  const passPct = Number(((passCount / totalRules) * 100).toFixed(1));
  const evPct = Math.round((guaranteedCount / totalParams) * 100);
  const wfPct = halted ? 0 : Math.round((completedStages / 6) * 100);

  const heroRadius = 80;
  const heroCirc = Math.PI * heroRadius;
  const heroOffset = heroCirc - (passPct / 100) * heroCirc;
  const heroColor =
    rejectCount > 0 ? "#EF4444" : incCount > 0 ? "#F59E0B" : "#10B981";

  const miniHeights = [38, 52, 44, 70, 62, 84, 76, 92, 68, 80, 95, 72, 64, 88, 78, 86];
  const shortNames = ["VIN", "VOUT", "IOUT", "VDO", "IQ", "COUT", "THM", "PIN"];

  const ramPct = halted ? 0 : selectedCandidate?.mpn === "HOSTILE-LDO-3V3" ? 58 : 42;
  const z3Pct = halted ? 0 : selectedCandidate?.mpn === "HOSTILE-LDO-3V3" ? 31 : 18;
  const tokPct = halted ? 0 : selectedCandidate?.mpn === "HOSTILE-LDO-3V3" ? 36 : 24;

  return (
    <div className="flex flex-col gap-3 shrink-0">
      {/* Hero Bento Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-3">
        {/* Left Hero Column: Qualification Score + Mini Histogram + Hero Arc Gauge */}
        <div className="lg:col-span-4 bg-[#0C1310] border border-[#1B2A23] rounded-xl p-4 flex flex-col justify-between gap-3 shadow-[0_8px_28px_rgba(0,0,0,0.35)]">
          <div>
            <div className="flex items-center justify-between mb-1">
              <span className="text-xs font-bold text-[#F8FAFC]">Qualification Score</span>
              <span className="font-mono text-[10px] px-1.5 py-0.5 rounded border border-dashed border-[#2C473B] text-[#94A3B8]">
                24 CHECKS
              </span>
            </div>
            <div className="font-mono text-3xl font-extrabold tracking-tight text-[#F8FAFC]">
              {passPct}%
            </div>
            <div className="font-mono text-[11px] text-emerald-400">
              {selectedCandidate?.mpn ?? "—"} · {passCount}/{totalRules} Rules UNSAT
            </div>
          </div>

          <div className="grid grid-cols-16 gap-1 items-end h-12 py-1">
            {miniHeights.map((h, i) => {
              const cls =
                rejectCount > 0 && i < 3
                  ? "bg-red-500/85"
                  : i % 2 === 0
                  ? "bg-emerald-400/80"
                  : "bg-[#1B2A23]";
              return (
                <div
                  key={i}
                  className={`rounded-sm ${cls}`}
                  style={{ height: `${h}%` }}
                />
              );
            })}
          </div>

          <div className="flex flex-col items-center">
            <svg viewBox="0 0 200 108" className="w-52 h-28 overflow-visible">
              <path
                d="M 18 96 A 80 80 0 0 1 182 96"
                fill="none"
                stroke="#14201B"
                strokeWidth="11"
                strokeLinecap="round"
              />
              <path
                d="M 18 96 A 80 80 0 0 1 182 96"
                fill="none"
                stroke={heroColor}
                strokeWidth="11"
                strokeLinecap="round"
                strokeDasharray={heroCirc}
                strokeDashoffset={heroOffset}
                style={{ filter: `drop-shadow(0 0 8px ${heroColor}66)` }}
                className="transition-all duration-500"
              />
              <text
                x="100"
                y="88"
                textAnchor="middle"
                className="font-mono text-2xl font-extrabold fill-[#F8FAFC]"
              >
                {passPct}%
              </text>
            </svg>
            <span className="font-mono text-[10px] text-[#64748B] tracking-wider uppercase">
              Overall Envelope Compliance
            </span>
          </div>
        </div>

        {/* Right Hero Column: 3 Arc Gauges + Spline Throughput + Dot Matrix */}
        <div className="lg:col-span-8 flex flex-col gap-3 min-w-0">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <SemiGauge
              label="Evidence Coverage"
              tag="DOCLING"
              subLeft={`${guaranteedCount} GUARANTEED`}
              subRight={`${totalParams - guaranteedCount} FLAGGED`}
              percent={evPct}
              valueText={`${evPct}%`}
              strokeColor="#10B981"
            />
            <SemiGauge
              label="Z3 Rule Pass Rate"
              tag="PHASE 2"
              subLeft={`${passCount} UNSAT`}
              subRight={`${rejectCount} SAT · ${incCount} UNK`}
              percent={passPct}
              valueText={`${passPct}%`}
              strokeColor={rejectCount > 0 ? "#EF4444" : incCount > 0 ? "#F59E0B" : "#38BDF8"}
            />
            <SemiGauge
              label="Verification Workflow"
              tag="PIPELINE"
              subLeft={halted ? "SIGKILL" : `${completedStages} / 6 STAGES`}
              subRight={halted ? "ROLLED BACK" : "HUMAN GATE"}
              percent={wfPct}
              valueText={halted ? "HALT" : `${wfPct}%`}
              strokeColor={halted ? "#EF4444" : "#F59E0B"}
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 flex-1">
            {/* Solver Throughput Spline */}
            <div className="bg-[#0C1310] border border-[#1B2A23] rounded-xl p-3.5 flex flex-col justify-between shadow-[0_8px_28px_rgba(0,0,0,0.35)]">
              <div className="flex items-center justify-between mb-1">
                <span className="text-xs font-bold text-[#E2E8F0]">
                  Solver Throughput &amp; Latency
                </span>
                <span className="font-mono text-[10.5px] px-2 py-0.5 rounded bg-[#090F0D] border border-[#1B2A23] text-[#94A3B8]">
                  {elapsedSeconds.toFixed(1)}s / 180s
                </span>
              </div>
              <svg viewBox="0 0 320 96" preserveAspectRatio="none" className="w-full h-24">
                <line x1="0" y1="20" x2="320" y2="20" stroke="#14201B" strokeWidth="1" />
                <line x1="0" y1="50" x2="320" y2="50" stroke="#14201B" strokeWidth="1" />
                <line x1="0" y1="80" x2="320" y2="80" stroke="#14201B" strokeWidth="1" />
                <path
                  d="M 0 78 C 55 72, 85 48, 145 54 C 205 62, 245 34, 320 40"
                  fill="none"
                  stroke="#2C473B"
                  strokeWidth="1.5"
                  strokeDasharray="4 3"
                />
                <path
                  d="M 0 82 C 50 80, 90 68, 140 50 C 190 34, 230 22, 320 20"
                  fill="none"
                  stroke="#10B981"
                  strokeWidth="2.5"
                  style={{ filter: "drop-shadow(0 0 6px rgba(16,185,129,0.55))" }}
                />
              </svg>
              <div className="flex justify-between font-mono text-[9.5px] text-[#64748B]">
                <span>TRIGGER</span>
                <span>KICAD</span>
                <span>DOCLING</span>
                <span>Z3 P1</span>
                <span>Z3 P2</span>
                <span>ECO</span>
              </div>
            </div>

            {/* Dot-Matrix Rule Activity Distribution */}
            <div className="bg-[#0C1310] border border-[#1B2A23] rounded-xl p-3.5 flex flex-col justify-between shadow-[0_8px_28px_rgba(0,0,0,0.35)]">
              <div className="flex items-center justify-between mb-1">
                <span className="text-xs font-bold text-[#E2E8F0]">
                  Rule Activity Distribution
                </span>
                <span className="font-mono text-[10.5px] px-2 py-0.5 rounded bg-[#090F0D] border border-[#1B2A23] text-[#94A3B8]">
                  {passCount} PASS · {rejectCount} REJ · {incCount} INC
                </span>
              </div>
              <div className="grid grid-cols-8 gap-1.5 items-end py-1">
                {rules.map((r, idx) => {
                  const color =
                    r.status === "BOUNDED_PASS"
                      ? "bg-emerald-400"
                      : r.status === "REJECT"
                      ? "bg-red-400"
                      : "bg-amber-400";
                  const dots = r.status === "BOUNDED_PASS" ? 5 : r.status === "REJECT" ? 2 : 3;
                  const isSel = r.rule_id === selectedRuleId;
                  return (
                    <button
                      key={r.rule_id}
                      type="button"
                      onClick={() => onSelectRuleIndex?.(idx)}
                      className={`flex flex-col items-center gap-1 p-1 rounded border cursor-pointer ${
                        isSel
                          ? "bg-[#131F1A] border-[#2C473B]"
                          : "border-transparent hover:bg-[#131F1A]"
                      }`}
                      title={`${r.rule_id}: ${r.status}`}
                    >
                      <div className="flex flex-col gap-1 h-12 justify-end">
                        {[5, 4, 3, 2, 1].map((row) => (
                          <span
                            key={row}
                            className={`w-1.5 h-1.5 rounded-full ${
                              row <= dots ? color : "bg-[#14201B]"
                            }`}
                          />
                        ))}
                      </div>
                      <span className="font-mono text-[9px] text-[#94A3B8]">
                        {shortNames[idx] ?? `R${idx + 1}`}
                      </span>
                    </button>
                  );
                })}
              </div>
              <div className="flex items-center justify-between text-[10px] font-mono text-[#64748B] pt-1 border-t border-[#1B2A23]">
                <span className="flex items-center gap-1">
                  <ShieldCheck className="w-3 h-3 text-emerald-400" /> Click column to inspect
                </span>
                <span>{verification?.tier ?? "NONE"}</span>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Resource Allocation & Subprocess Caps Rulers */}
      <div className="bg-[#0C1310] border border-[#1B2A23] rounded-xl px-4 py-3 shadow-[0_8px_28px_rgba(0,0,0,0.35)]">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <div className="flex justify-between font-mono text-[11px] mb-1">
              <span className="text-[#94A3B8]">Docling PDF RAM</span>
              <span className="text-[#F8FAFC]">
                {halted ? "0% (Killed)" : `${ramPct}% (${Math.round(ramPct * 5.12)} / 512 MB)`}
              </span>
            </div>
            <div className="h-2.5 rounded border border-[#1B2A23] bg-[#090F0D] overflow-hidden">
              <div
                className="h-full bg-gradient-to-r from-emerald-600 to-emerald-400 transition-all duration-300"
                style={{ width: `${ramPct}%` }}
              />
            </div>
            <div className="ruler-ticks mt-0.5" />
          </div>

          <div>
            <div className="flex justify-between font-mono text-[11px] mb-1">
              <span className="text-[#94A3B8]">Z3 Solver Time</span>
              <span className="text-[#F8FAFC]">
                {halted ? "0% (Halted)" : `${z3Pct}% (${(z3Pct / 10).toFixed(1)}s / 10.0s)`}
              </span>
            </div>
            <div className="h-2.5 rounded border border-[#1B2A23] bg-[#090F0D] overflow-hidden">
              <div
                className="h-full bg-gradient-to-r from-emerald-600 to-emerald-400 transition-all duration-300"
                style={{ width: `${z3Pct}%` }}
              />
            </div>
            <div className="ruler-ticks mt-0.5" />
          </div>

          <div>
            <div className="flex justify-between font-mono text-[11px] mb-1">
              <span className="text-[#94A3B8]">Schema Tokens</span>
              <span className="text-[#F8FAFC]">
                {halted ? "0% (Locked)" : `${tokPct}% (${(tokPct * 0.2).toFixed(1)}k / 20k)`}
              </span>
            </div>
            <div className="h-2.5 rounded border border-[#1B2A23] bg-[#090F0D] overflow-hidden">
              <div
                className="h-full bg-gradient-to-r from-emerald-600 to-emerald-400 transition-all duration-300"
                style={{ width: `${tokPct}%` }}
              />
            </div>
            <div className="ruler-ticks mt-0.5" />
          </div>
        </div>
      </div>
    </div>
  );
}

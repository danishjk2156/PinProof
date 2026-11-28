import { Cpu, GitCompare, Layers, Lock, ZoomIn, ZoomOut, RotateCcw } from "lucide-react";
import { useState } from "react";
import type { BoardConstraints, CandidateSpec, VerificationResult } from "../types/pinproof";
import type { ParsedKiCadData } from "./UploadRunModal";

interface KiCadVisualizerProps {
  boardConstraints: BoardConstraints;
  parsedKicad: ParsedKiCadData | null;
  selectedCandidate?: CandidateSpec;
  verification?: VerificationResult;
  kicadHashes: Record<string, string>;
}

interface VisualNode {
  ref: string;
  value: string;
  footprint: string;
  x: number;
  y: number;
  role: "target" | "cap" | "load" | "source";
  nets: string[];
}

const DEFAULT_NODES: VisualNode[] = [
  {
    ref: "J1",
    value: "USB-C / 5V_IN",
    footprint: "Conn_01x04",
    x: 68,
    y: 120,
    role: "source",
    nets: ["+5V_IN", "GND"],
  },
  {
    ref: "C1",
    value: "1uF X7R 16V",
    footprint: "C_0603",
    x: 185,
    y: 195,
    role: "cap",
    nets: ["+5V_IN", "GND"],
  },
  {
    ref: "U3",
    value: "LP2985-33DBVR",
    footprint: "SOT-23-5",
    x: 315,
    y: 120,
    role: "target",
    nets: ["+5V_IN", "GND", "EN_LDO", "+3V3_SYS"],
  },
  {
    ref: "C2",
    value: "10uF / 15mOhm ESR",
    footprint: "C_0805",
    x: 455,
    y: 195,
    role: "cap",
    nets: ["+3V3_SYS", "GND"],
  },
  {
    ref: "U1",
    value: "STM32L432KC",
    footprint: "LQFP-32",
    x: 565,
    y: 120,
    role: "load",
    nets: ["+3V3_SYS", "EN_LDO", "GND"],
  },
];

export function KiCadVisualizer({
  boardConstraints,
  parsedKicad,
  selectedCandidate,
  verification,
  kicadHashes,
}: KiCadVisualizerProps) {
  const [mode, setMode] = useState<"schematic" | "pcb">("schematic");
  const [zoom, setZoom] = useState(1);
  const [previewEcoSwap, setPreviewEcoSwap] = useState(false);
  const [selectedRef, setSelectedRef] = useState(boardConstraints.target_ref || "U3");

  // Merge uploaded parsed KiCad components into canvas if provided
  const nodes: VisualNode[] =
    parsedKicad && parsedKicad.components.length > 0
      ? parsedKicad.components.slice(0, 8).map((c, idx) => ({
          ref: c.ref,
          value: c.value || "Component",
          footprint: c.footprint || "SMD",
          x: 75 + (idx % 4) * 155,
          y: idx < 4 ? 95 : 210,
          role:
            c.ref === boardConstraints.target_ref
              ? "target"
              : c.ref.startsWith("C")
                ? "cap"
                : c.ref.startsWith("J")
                  ? "source"
                  : "load",
          nets: parsedKicad.nets.length > 0 ? parsedKicad.nets.slice(0, 4) : ["+5V_IN", "+3V3_SYS", "GND"],
        }))
      : DEFAULT_NODES;

  const activeNode = nodes.find((n) => n.ref === selectedRef) ?? nodes[0];
  const targetVerdict = verification?.verdict ?? "REJECT";
  const targetColor =
    previewEcoSwap || targetVerdict === "BOUNDED_PASS"
      ? "#10B981"
      : targetVerdict === "INCOMPLETE"
        ? "#F59E0B"
        : "#EF4444";

  const displayedTargetMpn =
    previewEcoSwap && selectedCandidate
      ? selectedCandidate.mpn
      : boardConstraints.target_mpn;

  return (
    <div className="bg-[#0C1310] border border-[#1B2A23] rounded-xl overflow-hidden flex flex-col">
      {/* Header Toolbar */}
      <div className="px-4 py-2.5 border-b border-[#1B2A23] flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Cpu className="w-4 h-4 text-emerald-400" />
          <span className="text-xs font-bold uppercase tracking-wider text-[#F8FAFC]">
            KiCad 10 Interactive Visualizer
          </span>
          <span className="font-mono text-[10.5px] px-2 py-0.5 rounded bg-emerald-500/10 border border-emerald-500/30 text-emerald-300">
            {boardConstraints.board_id} · {Object.keys(kicadHashes).length} files locked
          </span>
        </div>

        <div className="flex items-center gap-2">
          <div className="flex bg-[#050A08] border border-[#1B2A23] rounded-lg p-0.5">
            <button
              type="button"
              onClick={() => setMode("schematic")}
              className={`px-2.5 py-1 rounded text-[11px] font-medium cursor-pointer ${
                mode === "schematic" ? "bg-emerald-500/20 text-emerald-300" : "text-[#94A3B8]"
              }`}
            >
              Schematic
            </button>
            <button
              type="button"
              onClick={() => setMode("pcb")}
              className={`px-2.5 py-1 rounded text-[11px] font-medium cursor-pointer ${
                mode === "pcb" ? "bg-emerald-500/20 text-emerald-300" : "text-[#94A3B8]"
              }`}
            >
              PCB Footprint
            </button>
          </div>

          <button
            type="button"
            onClick={() => setPreviewEcoSwap((p) => !p)}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] font-medium border cursor-pointer ${
              previewEcoSwap
                ? "bg-emerald-500/15 border-emerald-500/45 text-emerald-300"
                : "bg-[#050A08] border-[#1B2A23] text-[#94A3B8] hover:text-[#F8FAFC]"
            }`}
          >
            <GitCompare className="w-3 h-3" />
            {previewEcoSwap ? "ECO Swap Preview: ON" : "Preview ECO Swap"}
          </button>

          <div className="flex items-center gap-1 bg-[#050A08] border border-[#1B2A23] rounded-lg px-1.5 py-0.5">
            <button
              type="button"
              onClick={() => setZoom((z) => Math.max(0.7, Number((z - 0.1).toFixed(1))))}
              className="p-1 text-[#94A3B8] hover:text-[#F8FAFC] cursor-pointer"
              title="Zoom out"
            >
              <ZoomOut className="w-3.5 h-3.5" />
            </button>
            <span className="font-mono text-[10px] text-[#94A3B8] w-9 text-center">
              {Math.round(zoom * 100)}%
            </span>
            <button
              type="button"
              onClick={() => setZoom((z) => Math.min(1.5, Number((z + 0.1).toFixed(1))))}
              className="p-1 text-[#94A3B8] hover:text-[#F8FAFC] cursor-pointer"
              title="Zoom in"
            >
              <ZoomIn className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              onClick={() => setZoom(1)}
              className="p-1 text-[#94A3B8] hover:text-[#F8FAFC] cursor-pointer"
              title="Reset zoom"
            >
              <RotateCcw className="w-3 h-3" />
            </button>
          </div>
        </div>
      </div>

      {/* Canvas + Inspector */}
      <div className="grid grid-cols-1 lg:grid-cols-12 min-h-[340px]">
        {/* Interactive SVG Canvas */}
        <div className="lg:col-span-8 bg-[#050A08] border-b lg:border-b-0 lg:border-r border-[#1B2A23] relative overflow-auto p-3 flex items-center justify-center">
          <svg
            viewBox="0 0 680 280"
            className="w-full h-[300px] transition-transform duration-150"
            style={{ transform: `scale(${zoom})`, transformOrigin: "center center" }}
          >
            <defs>
              <pattern id="kicadGrid" width="20" height="20" patternUnits="userSpaceOnUse">
                <path d="M 20 0 L 0 0 0 20" fill="none" stroke="rgba(16,185,129,0.08)" strokeWidth="1" />
              </pattern>
            </defs>
            <rect width="680" height="280" fill="url(#kicadGrid)" rx="8" />

            {mode === "pcb" && (
              <rect
                x="28"
                y="24"
                width="624"
                height="232"
                rx="10"
                fill="rgba(16,185,129,0.03)"
                stroke="#10B981"
                strokeWidth="1.5"
                strokeDasharray="6 4"
              />
            )}

            {/* Power & Signal Nets */}
            <g strokeWidth={mode === "pcb" ? "3" : "1.8"} fill="none">
              <path d="M 118 120 L 265 120" stroke="#F59E0B" opacity="0.85" />
              <path d="M 185 120 L 185 170" stroke="#F59E0B" opacity="0.7" />
              <path d="M 365 120 L 515 120" stroke="#10B981" opacity="0.9" />
              <path d="M 455 120 L 455 170" stroke="#10B981" opacity="0.7" />
              <path d="M 185 225 L 455 225" stroke="#475569" strokeDasharray="4 3" />
            </g>

            {/* Net Labels */}
            <text x="165" y="110" fill="#F59E0B" fontSize="9.5" fontFamily="JetBrains Mono, monospace">
              +5V_IN ({boardConstraints.vin_v.nom}V / {boardConstraints.vin_v.surge_max}V surge)
            </text>
            <text x="395" y="110" fill="#10B981" fontSize="9.5" fontFamily="JetBrains Mono, monospace">
              +3V3_SYS ({boardConstraints.vout_v.nom}V)
            </text>
            <text x="305" y="242" fill="#64748B" fontSize="9" fontFamily="JetBrains Mono, monospace">
              GND RETURN
            </text>

            {/* Component Nodes */}
            {nodes.map((node) => {
              const isTarget = node.role === "target";
              const isSelected = node.ref === activeNode.ref;
              const stroke = isTarget ? targetColor : isSelected ? "#3B82F6" : "#334155";
              const fill = isTarget ? `${targetColor}18` : "#0C1310";
              const displayVal = isTarget ? displayedTargetMpn : node.value;

              return (
                <g
                  key={node.ref}
                  onClick={() => setSelectedRef(node.ref)}
                  className="cursor-pointer"
                >
                  <rect
                    x={node.x - 52}
                    y={node.y - 28}
                    width="104"
                    height="56"
                    rx={mode === "pcb" ? "4" : "8"}
                    fill={fill}
                    stroke={stroke}
                    strokeWidth={isSelected || isTarget ? "2" : "1.2"}
                  />
                  {mode === "pcb" && (
                    <>
                      <rect x={node.x - 56} y={node.y - 16} width="6" height="8" fill="#D97706" rx="1" />
                      <rect x={node.x - 56} y={node.y + 8} width="6" height="8" fill="#D97706" rx="1" />
                      <rect x={node.x + 50} y={node.y - 16} width="6" height="8" fill="#D97706" rx="1" />
                      <rect x={node.x + 50} y={node.y + 8} width="6" height="8" fill="#D97706" rx="1" />
                    </>
                  )}
                  <text
                    x={node.x}
                    y={node.y - 8}
                    textAnchor="middle"
                    fill="#F8FAFC"
                    fontSize="11"
                    fontWeight="700"
                    fontFamily="JetBrains Mono, monospace"
                  >
                    {node.ref}
                  </text>
                  <text
                    x={node.x}
                    y={node.y + 6}
                    textAnchor="middle"
                    fill={isTarget ? targetColor : "#94A3B8"}
                    fontSize="8.5"
                    fontFamily="JetBrains Mono, monospace"
                  >
                    {displayVal.slice(0, 16)}
                  </text>
                  <text
                    x={node.x}
                    y={node.y + 19}
                    textAnchor="middle"
                    fill="#64748B"
                    fontSize="8"
                    fontFamily="JetBrains Mono, monospace"
                  >
                    {node.footprint}
                  </text>
                </g>
              );
            })}
          </svg>
        </div>

        {/* Right Component & Net Inspector */}
        <div className="lg:col-span-4 p-4 flex flex-col justify-between gap-3 bg-[#090F0D]">
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Layers className="w-4 h-4 text-emerald-400" />
                <span className="text-xs font-bold text-[#F8FAFC]">
                  Component Inspector — {activeNode.ref}
                </span>
              </div>
              {activeNode.role === "target" && (
                <span
                  className="font-mono text-[10px] font-bold px-2 py-0.5 rounded border"
                  style={{
                    color: targetColor,
                    borderColor: `${targetColor}66`,
                    backgroundColor: `${targetColor}1A`,
                  }}
                >
                  {previewEcoSwap ? "ECO STAGED" : targetVerdict}
                </span>
              )}
            </div>

            <div className="bg-[#050A08] border border-[#1B2A23] rounded-lg p-3 space-y-2 text-xs">
              <div className="flex justify-between">
                <span className="text-[#64748B]">Value / MPN</span>
                <span className="font-mono text-[#F8FAFC]">
                  {activeNode.role === "target" ? displayedTargetMpn : activeNode.value}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#64748B]">Footprint</span>
                <span className="font-mono text-[#94A3B8]">{activeNode.footprint}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#64748B]">Connected Nets</span>
                <span className="font-mono text-emerald-400">{activeNode.nets.join(", ")}</span>
              </div>
            </div>

            {selectedCandidate && activeNode.role === "target" && (
              <div className="bg-[#050A08] border border-[#1B2A23] rounded-lg p-3 space-y-1.5">
                <div className="text-[10px] font-bold uppercase tracking-wider text-[#64748B]">
                  Pin-Map Parity ({selectedCandidate.package_code})
                </div>
                <div className="grid grid-cols-2 gap-1.5 font-mono text-[11px]">
                  {Object.entries(selectedCandidate.pin_map).map(([pin, sig]) => (
                    <div key={pin} className="flex justify-between bg-[#0C1310] px-2 py-1 rounded">
                      <span className="text-[#64748B]">Pin {pin}</span>
                      <span className="text-emerald-300">{sig}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          <div className="flex items-center gap-2 text-[11px] text-[#94A3B8] bg-[#050A08] border border-[#1B2A23] rounded-lg px-3 py-2">
            <Lock className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
            <span>
              Original KiCad project is read-only. ECO edits run only in isolated Git worktree.
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}

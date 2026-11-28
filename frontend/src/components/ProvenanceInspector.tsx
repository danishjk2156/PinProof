import { Check, Copy, FileText } from "lucide-react";
import { useState } from "react";
import type { CandidateSpec, EvidenceStatus } from "../types/pinproof";

interface ProvenanceInspectorProps {
  candidate: CandidateSpec | undefined;
  activeParamKey: string;
}

function evidenceBadgeClass(status: EvidenceStatus): string {
  switch (status) {
    case "GUARANTEED_BOUND":
      return "bg-emerald-500/15 text-emerald-400 border-emerald-500/35";
    case "CONFLICT":
      return "bg-red-500/15 text-red-400 border-red-500/35";
    default:
      return "bg-amber-500/15 text-amber-400 border-amber-500/35";
  }
}

export function ProvenanceInspector({
  candidate,
  activeParamKey,
}: ProvenanceInspectorProps) {
  const [copied, setCopied] = useState(false);

  if (!candidate) {
    return (
      <div className="bg-[#111827] border border-[#1F2937] rounded-lg p-4 text-xs text-[#94A3B8]">
        Select a candidate to inspect datasheet provenance.
      </div>
    );
  }

  const param =
    candidate.parameters[activeParamKey] ??
    Object.values(candidate.parameters)[0];

  const handleCopySha = () => {
    void navigator.clipboard?.writeText(candidate.source_sha256);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  return (
    <div className="bg-[#111827] border border-[#1F2937] rounded-lg flex flex-col min-h-0 overflow-hidden">
      <div className="px-4 py-2.5 border-b border-[#1F2937] flex items-center justify-between shrink-0">
        <div className="flex items-center gap-2">
          <FileText className="w-3.5 h-3.5 text-blue-400" />
          <span className="text-xs font-bold uppercase tracking-wider text-[#F8FAFC]">
            Datasheet Provenance Inspector
          </span>
        </div>
        {param && (
          <span className="font-mono text-[11px] text-blue-400 bg-blue-500/10 border border-blue-500/30 px-2 py-0.5 rounded">
            Page {param.page} · {candidate.datasheet_rev}
          </span>
        )}
      </div>

      <div className="p-3 flex flex-col gap-3 overflow-y-auto flex-1">
        {/* Datasheet Table Snippet with Bounding Box */}
        <div className="bg-[#0B0F19] border border-[#1F2937] rounded-md p-3">
          <div className="flex items-center justify-between text-[10px] font-mono text-[#94A3B8] mb-2">
            <span>Docling Extracted Table Region</span>
            {param && (
              <span className="text-amber-400">
                bbox [{param.bbox.map((n) => n.toFixed(1)).join(", ")}]
              </span>
            )}
          </div>
          <table className="w-full border-collapse font-mono text-[11px]">
            <thead>
              <tr className="border-b border-[#1F2937] text-[#94A3B8] text-[10px]">
                <th className="text-left py-1 px-2">Parameter</th>
                <th className="text-left py-1 px-2">Value</th>
                <th className="text-left py-1 px-2">Rating</th>
              </tr>
            </thead>
            <tbody>
              <tr className="bg-amber-500/10 outline outline-1 outline-amber-500/60 text-[#F8FAFC]">
                <td className="py-1.5 px-2 font-semibold">{activeParamKey}</td>
                <td className="py-1.5 px-2">
                  {param ? `${param.value} ${param.unit}` : "NOT_FOUND"}
                </td>
                <td className="py-1.5 px-2">{param?.rating_type ?? "—"}</td>
              </tr>
            </tbody>
          </table>
        </div>

        {/* Metadata Chips */}
        <div className="grid grid-cols-2 gap-2">
          <div className="bg-[#0B0F19] border border-[#1F2937] rounded p-2">
            <div className="text-[10px] uppercase font-bold text-[#94A3B8] mb-1">
              Source PDF SHA-256
            </div>
            <button
              type="button"
              onClick={handleCopySha}
              className="flex items-center justify-between w-full font-mono text-[11px] text-emerald-400 hover:text-emerald-300 cursor-pointer"
              title={candidate.source_sha256}
            >
              <span className="truncate">{candidate.source_sha256.slice(0, 18)}…</span>
              {copied ? <Check className="w-3 h-3 shrink-0" /> : <Copy className="w-3 h-3 shrink-0" />}
            </button>
          </div>

          <div className="bg-[#0B0F19] border border-[#1F2937] rounded p-2">
            <div className="text-[10px] uppercase font-bold text-[#94A3B8] mb-1">
              Evidence Status
            </div>
            {param && (
              <span
                className={`inline-flex items-center px-2 py-0.5 rounded text-[10px] font-bold border ${evidenceBadgeClass(
                  param.evidence_status
                )}`}
              >
                {param.evidence_status}
              </span>
            )}
          </div>
        </div>

        {/* Conditions & Verbatim Quote */}
        {param && (
          <div className="bg-[#0B0F19] border border-[#1F2937] border-l-2 border-l-emerald-500 rounded p-2.5 flex flex-col gap-1">
            <div className="text-[10px] font-mono text-[#94A3B8]">
              Conditions: <span className="text-[#F8FAFC]">{param.conditions}</span>
            </div>
            <div className="font-mono text-[11px] text-[#E2E8F0] leading-relaxed">
              &ldquo;{param.verbatim_text}&rdquo;
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

import * as Tabs from "@radix-ui/react-tabs";
import { AlertOctagon, CheckCircle2, ExternalLink, HelpCircle } from "lucide-react";
import type { CandidateSpec, RuleResult, VerificationResult } from "../types/pinproof";

interface VerificationMatrixProps {
  candidates: CandidateSpec[];
  verifications: Record<string, VerificationResult>;
  selectedMpn: string;
  onSelectMpn: (mpn: string) => void;
  selectedRuleId: string;
  onSelectRule: (rule: RuleResult) => void;
}

function VerdictBadge({ verdict }: { verdict: string }) {
  if (verdict === "BOUNDED_PASS" || verdict === "UNSAT") {
    return (
      <span className="inline-flex items-center px-2 py-0.5 rounded text-[10px] font-bold bg-emerald-500/15 text-emerald-400 border border-emerald-500/35">
        {verdict}
      </span>
    );
  }
  if (verdict === "REJECT" || verdict === "SAT") {
    return (
      <span className="inline-flex items-center px-2 py-0.5 rounded text-[10px] font-bold bg-red-500/15 text-red-400 border border-red-500/35">
        {verdict}
      </span>
    );
  }
  if (verdict === "HUMAN_REVIEW") {
    return (
      <span className="inline-flex items-center px-2 py-0.5 rounded text-[10px] font-bold bg-blue-500/15 text-blue-400 border border-blue-500/35">
        {verdict}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center px-2 py-0.5 rounded text-[10px] font-bold bg-amber-500/15 text-amber-400 border border-amber-500/35">
      {verdict}
    </span>
  );
}

export function VerificationMatrix({
  candidates,
  verifications,
  selectedMpn,
  onSelectMpn,
  selectedRuleId,
  onSelectRule,
}: VerificationMatrixProps) {
  const activeVerification = verifications[selectedMpn];
  const failedRules = activeVerification?.rules.filter((r) => r.status === "REJECT") ?? [];
  const selectedRule =
    activeVerification?.rules.find((r) => r.rule_id === selectedRuleId) ??
    failedRules[0] ??
    activeVerification?.rules[0];

  return (
    <div className="bg-[#111827] border border-[#1F2937] rounded-lg flex flex-col min-h-0 overflow-hidden">
      <div className="px-4 py-2.5 border-b border-[#1F2937] flex items-center justify-between gap-2 shrink-0">
        <div className="flex items-center gap-2">
          <span className="text-xs font-bold uppercase tracking-wider text-[#F8FAFC]">
            Two-Phase Z3 Verification Matrix
          </span>
          {activeVerification && (
            <span className="font-mono text-[11px] text-emerald-400 bg-emerald-500/10 border border-emerald-500/30 px-2 py-0.5 rounded">
              Phase 1 D(x): {activeVerification.phase1_domain_sat ? "SAT" : "UNSAT"}
            </span>
          )}
        </div>
        {activeVerification && (
          <span className="font-mono text-[11px] text-[#94A3B8]">
            Tier: <strong className="text-[#F8FAFC]">{activeVerification.tier}</strong>
          </span>
        )}
      </div>

      <Tabs.Root value={selectedMpn} onValueChange={onSelectMpn} className="flex flex-col flex-1 min-h-0">
        <Tabs.List className="flex border-b border-[#1F2937] bg-[#0B0F19] px-2 pt-2 gap-1 shrink-0">
          {candidates.map((cand) => {
            const ver = verifications[cand.mpn];
            const isSelected = cand.mpn === selectedMpn;
            return (
              <Tabs.Trigger
                key={cand.mpn}
                value={cand.mpn}
                className={`px-3 py-1.5 text-xs font-mono font-semibold rounded-t-md border border-b-0 flex items-center gap-2 cursor-pointer transition-colors ${
                  isSelected
                    ? "bg-[#111827] border-[#1F2937] text-[#F8FAFC]"
                    : "bg-transparent border-transparent text-[#94A3B8] hover:text-[#F8FAFC]"
                }`}
              >
                <span>{cand.mpn}</span>
                {ver && <VerdictBadge verdict={ver.verdict} />}
              </Tabs.Trigger>
            );
          })}
        </Tabs.List>

        <div className="p-3 overflow-y-auto flex-1">
          <table className="w-full border-collapse text-xs">
            <thead>
              <tr className="border-b border-[#1F2937] text-[10px] font-bold uppercase tracking-wider text-[#94A3B8]">
                <th className="text-left py-1.5 px-2">Rule ID</th>
                <th className="text-left py-1.5 px-2">Candidate Spec</th>
                <th className="text-left py-1.5 px-2">Board Limit</th>
                <th className="text-left py-1.5 px-2">Z3 Query</th>
                <th className="text-left py-1.5 px-2">Verdict</th>
              </tr>
            </thead>
            <tbody>
              {activeVerification?.rules.map((rule) => {
                const isRowSelected = rule.rule_id === selectedRuleId;
                const isFail = rule.status === "REJECT";
                return (
                  <tr
                    key={rule.rule_id}
                    onClick={() => onSelectRule(rule)}
                    className={`border-b border-[#1F2937]/60 cursor-pointer transition-colors ${
                      isRowSelected
                        ? "bg-[#182235]"
                        : isFail
                        ? "bg-red-500/5 hover:bg-red-500/10"
                        : "hover:bg-[#182235]/60"
                    }`}
                  >
                    <td className="py-1.5 px-2 font-mono font-semibold text-[#F8FAFC] flex items-center gap-1.5">
                      {rule.status === "BOUNDED_PASS" && (
                        <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                      )}
                      {rule.status === "REJECT" && (
                        <AlertOctagon className="w-3.5 h-3.5 text-red-400 shrink-0" />
                      )}
                      {(rule.status === "INCOMPLETE" || rule.status === "HUMAN_REVIEW") && (
                        <HelpCircle className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                      )}
                      <span>{rule.rule_id}</span>
                    </td>
                    <td className="py-1.5 px-2 font-mono text-[#94A3B8]">{rule.measured ?? "—"}</td>
                    <td className="py-1.5 px-2 font-mono text-[#94A3B8]">{rule.limit ?? "—"}</td>
                    <td className="py-1.5 px-2 font-mono">
                      <VerdictBadge verdict={rule.z3_result} />
                    </td>
                    <td className="py-1.5 px-2">
                      <VerdictBadge verdict={rule.status} />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>

          {/* Counterexample Callout for Failed Rule */}
          {selectedRule && selectedRule.status === "REJECT" && selectedRule.counterexample && (
            <div className="mt-3 bg-red-500/10 border border-red-500/40 rounded-md p-3">
              <div className="flex items-center justify-between mb-1">
                <span className="font-mono text-xs font-bold text-red-300">
                  Z3 Phase 2 Counterexample: D(x) ∧ ¬S_k(x) → SAT
                </span>
                {selectedRule.evidence_ref && (
                  <span className="inline-flex items-center gap-1 font-mono text-[11px] text-blue-400">
                    Page {selectedRule.evidence_ref.page} · {selectedRule.evidence_ref.source_sha256}
                    <ExternalLink className="w-3 h-3" />
                  </span>
                )}
              </div>
              <div className="font-mono text-xs text-[#F8FAFC]">
                Rule <span className="text-red-300">{selectedRule.rule_id}</span> violated at{" "}
                {Object.entries(selectedRule.counterexample)
                  .map(([k, v]) => `${k}=${v}`)
                  .join(", ")}
              </div>
            </div>
          )}
        </div>
      </Tabs.Root>
    </div>
  );
}

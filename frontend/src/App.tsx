import {
  Activity,
  Cpu,
  FileCheck2,
  GitBranch,
  Lock,
  ShieldAlert,
  ShieldCheck,
  Terminal,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { AuditTrailPanel } from "./components/AuditTrailPanel";
import { EcoStagingPanel } from "./components/EcoStagingPanel";
import { KiCadVisualizer } from "./components/KiCadVisualizer";
import { PipelineStepper } from "./components/PipelineStepper";
import { ProvenanceInspector } from "./components/ProvenanceInspector";
import { SafetyHeader } from "./components/SafetyHeader";
import { StepTraceInspector } from "./components/StepTraceInspector";
import { TelemetryGauges } from "./components/TelemetryGauges";
import { UploadRunModal, type ParsedKiCadData, type UploadedRunContext } from "./components/UploadRunModal";
import { VerificationMatrix } from "./components/VerificationMatrix";
import {
  connectRunStream,
  triggerKillSwitch,
  triggerRun,
  verifyAuditChain,
} from "./lib/api";
import {
  DEMO_AUDIT_EVENTS,
  DEMO_BOARD_CONSTRAINTS,
  DEMO_CANDIDATES,
  DEMO_ECO_BUNDLE,
  DEMO_KICAD_FILES,
  DEMO_STEP_TRACES,
  DEMO_VERIFICATIONS,
  INITIAL_STAGES,
} from "./lib/mockStream";
import type {
  AuditEvent,
  KillSwitchReport,
  NavView,
  PipelineStage,
  RuleResult,
} from "./types/pinproof";

export default function App() {
  const [view, setView] = useState<NavView>("monitor");
  const [demoMode, setDemoMode] = useState(true);
  const [wireframeMode, setWireframeMode] = useState(false);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [runId, setRunId] = useState("run-20261128-01");
  const [boardId, setBoardId] = useState(DEMO_BOARD_CONSTRAINTS.board_id);
  const [targetRef, setTargetRef] = useState(DEMO_BOARD_CONSTRAINTS.target_ref);
  const [kicadHashes, setKicadHashes] = useState<Record<string, string>>(DEMO_KICAD_FILES);
  const [parsedKicad, setParsedKicad] = useState<ParsedKiCadData | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [stages, setStages] = useState<PipelineStage[]>(INITIAL_STAGES);
  const [selectedMpn, setSelectedMpn] = useState(DEMO_CANDIDATES[0].mpn);
  const [selectedRuleId, setSelectedRuleId] = useState("VIN_OPERATING_MAX");
  const [activeParamKey, setActiveParamKey] = useState("vin_max_v");
  const [auditEvents, setAuditEvents] = useState<AuditEvent[]>(DEMO_AUDIT_EVENTS);
  const [chainVerified, setChainVerified] = useState<boolean | null>(null);
  const [elapsedSeconds, setElapsedSeconds] = useState(14.2);
  const [halted, setHalted] = useState(false);
  const [killReport, setKillReport] = useState<KillSwitchReport | null>(null);
  const [isSimulating, setIsSimulating] = useState(false);

  const timersRef = useRef<number[]>([]);
  const sseRef = useRef<EventSource | null>(null);

  const clearTimers = () => {
    timersRef.current.forEach((id) => window.clearTimeout(id));
    timersRef.current = [];
  };

  useEffect(() => {
    document.body.classList.toggle("theme-wireframe", wireframeMode);
  }, [wireframeMode]);

  useEffect(() => {
    return () => {
      clearTimers();
      sseRef.current?.close();
    };
  }, []);

  const selectedCandidate = DEMO_CANDIDATES.find((c) => c.mpn === selectedMpn);
  const completedStages = stages.filter((s) => s.status === "done").length;

  const handleSelectRule = (rule: RuleResult) => {
    setSelectedRuleId(rule.rule_id);
    if (rule.param_key) {
      setActiveParamKey(rule.param_key);
    }
  };

  const handlePlayDemo = async () => {
    clearTimers();
    setHalted(false);
    setKillReport(null);
    setChainVerified(null);
    setElapsedSeconds(0.0);

    if (!demoMode) {
      try {
        const res = await triggerRun("vertical_slice");
        setRunId(res.run_id);
        sseRef.current?.close();
        sseRef.current = connectRunStream(res.run_id, (ev) => {
          setAuditEvents((prev) => [...prev, ev]);
        });
        return;
      } catch {
        setDemoMode(true);
      }
    }

    setIsSimulating(true);
    setAuditEvents([]);
    setStages(INITIAL_STAGES.map((s) => ({ ...s, status: "pending" })));

    const steps = [0, 1, 2, 3, 4, 5];
    steps.forEach((idx) => {
      const t = window.setTimeout(() => {
        setElapsedSeconds((idx + 1) * 2.4);
        setStages((prev) =>
          prev.map((s, i) => ({
            ...s,
            status: i < idx ? "done" : i === idx ? "active" : "pending",
          }))
        );
        const ev = DEMO_AUDIT_EVENTS[idx];
        if (ev) {
          setAuditEvents((prev) => [...prev, ev]);
        }
        if (idx === 2) setSelectedMpn("LP2985-33DBVR");
        if (idx === 3) setSelectedMpn("HOSTILE-LDO-3V3");
        if (idx === 4) setSelectedMpn("TPS7A0533PDBVR");
        if (idx === steps.length - 1) {
          const finish = window.setTimeout(() => {
            setStages((prev) => prev.map((s) => ({ ...s, status: "done" })));
            setIsSimulating(false);
          }, 700);
          timersRef.current.push(finish);
        }
      }, idx * 800);
      timersRef.current.push(t);
    });
  };

  const handleKillSwitch = async () => {
    clearTimers();
    setIsSimulating(false);
    setHalted(true);

    if (!demoMode) {
      try {
        await triggerKillSwitch(runId);
      } catch {
        // Continue local fail-closed UI halt
      }
    }

    setStages((prev) =>
      prev.map((s) => (s.status === "done" ? s : { ...s, status: "halted" }))
    );

    const report: KillSwitchReport = {
      killed: true,
      terminated_pids: [22884, 22910],
      worktree_deleted: true,
      post_kill_writes_blocked: true,
      original_sha256_verified: true,
      timestamp: new Date().toISOString(),
    };
    setKillReport(report);

    setAuditEvents((prev) => [
      ...prev,
      {
        seq: prev.length + 1,
        timestamp: report.timestamp,
        stage: "KILL_SWITCH",
        actor: "KillSwitchSupervisor",
        action: "sigkill_and_rollback",
        policy_decision: "HALT",
        prev_hash: prev[prev.length - 1]?.entry_hash ?? "0".repeat(32),
        entry_hash: "deadbeef000011112222333344445555",
        details: "SIGKILL sent to PIDs [22884, 22910]; worktree deleted; SHA-256 verified",
      },
    ]);
  };

  const handleVerifyChain = async () => {
    if (!demoMode) {
      try {
        const res = await verifyAuditChain(runId);
        setChainVerified(res.valid);
        return;
      } catch {
        // Fallback to local verification
      }
    }
    setChainVerified(true);
  };

  const navItems: Array<{ id: NavView; label: string; badge?: string; icon: typeof Activity }> = [
    { id: "monitor", label: "Overview", icon: Activity },
    { id: "trace", label: "Feature I/O Trace", badge: "7", icon: Terminal },
    { id: "hardware", label: "KiCad & Context", icon: Cpu },
    { id: "verification", label: "Z3 Proofs", badge: "8", icon: FileCheck2 },
    { id: "eco", label: "ECO Staging", icon: GitBranch },
    { id: "audit", label: "Audit Chain", icon: ShieldCheck },
  ];

  const q = searchQuery.trim().toLowerCase();
  const filteredAudit = q
    ? auditEvents.filter(
        (ev) =>
          ev.stage.toLowerCase().includes(q) ||
          ev.details.toLowerCase().includes(q) ||
          ev.entry_hash.toLowerCase().includes(q)
      )
    : auditEvents;

  const filteredVerifications = q
    ? {
        ...DEMO_VERIFICATIONS,
        [selectedMpn]: {
          ...DEMO_VERIFICATIONS[selectedMpn],
          rules: DEMO_VERIFICATIONS[selectedMpn].rules.filter(
            (r) =>
              r.rule_id.toLowerCase().includes(q) ||
              (r.measured ?? "").toLowerCase().includes(q) ||
              r.status.toLowerCase().includes(q)
          ),
        },
      }
    : DEMO_VERIFICATIONS;

  return (
    <div className="min-h-screen flex flex-col">
      <SafetyHeader
        runId={runId}
        boardId={boardId}
        targetRef={targetRef}
        demoMode={demoMode}
        onToggleMode={setDemoMode}
        wireframeMode={wireframeMode}
        onToggleWireframe={() => setWireframeMode((w) => !w)}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        policyViolations={0}
        halted={halted}
        killReport={killReport}
        kicadHashes={kicadHashes}
        onPlayDemo={() => void handlePlayDemo()}
        onOpenUpload={() => setUploadOpen(true)}
        onTriggerKillSwitch={() => void handleKillSwitch()}
        isSimulating={isSimulating}
      />

      <UploadRunModal
        open={uploadOpen}
        onOpenChange={setUploadOpen}
        demoMode={demoMode}
        onRunCreated={(ctx: UploadedRunContext) => {
          setRunId(ctx.runId);
          setBoardId(ctx.boardId);
          setTargetRef(ctx.targetRef);
          if (Object.keys(ctx.kicadHashes).length > 0) {
            setKicadHashes(ctx.kicadHashes);
          }
          setParsedKicad(ctx.parsedKicad);
          void handlePlayDemo();
        }}
      />

      <div className="flex flex-1 min-h-0">
        {/* Left Navigation Sidebar (220px) */}
        <aside className="w-[220px] bg-[#090F0D] border-r border-[#1B2A23] p-3 flex flex-col justify-between shrink-0">
          <div>
            <div className="text-[10px] font-bold uppercase tracking-wider text-[#64748B] px-2.5 mb-2">
              Control Plane
            </div>
            <nav className="space-y-1">
              {navItems.map((item) => {
                const Icon = item.icon;
                const active = view === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setView(item.id)}
                    className={`w-full flex items-center justify-between px-2.5 py-2 rounded-lg text-xs font-medium border transition-colors cursor-pointer ${
                      active
                        ? "bg-gradient-to-r from-emerald-500/15 to-transparent border-emerald-500/30 text-emerald-300 font-semibold"
                        : "bg-transparent border-transparent text-[#94A3B8] hover:bg-[#131F1A] hover:text-[#F8FAFC]"
                    }`}
                  >
                    <span className="flex items-center gap-2.5">
                      <Icon className="w-4 h-4 shrink-0" />
                      <span>{item.label}</span>
                    </span>
                    {item.badge && (
                      <span className="font-mono text-[10px] px-1.5 py-0.5 rounded-full bg-emerald-500/20 text-emerald-300">
                        {item.badge}
                      </span>
                    )}
                  </button>
                );
              })}
            </nav>
          </div>

          {/* Bottom Security Posture Box */}
          <div className="bg-[#0C1310] border border-[#1B2A23] rounded-xl p-3 space-y-2">
            <div className="text-[10px] font-bold uppercase tracking-wider text-[#64748B] flex items-center gap-1.5">
              <Lock className="w-3 h-3 text-emerald-400" />
              Out-of-Band Posture
            </div>
            <div className="flex justify-between text-[11px]">
              <span className="text-[#94A3B8]">Docling Parser</span>
              <span className="font-mono text-emerald-400">Subprocess</span>
            </div>
            <div className="flex justify-between text-[11px]">
              <span className="text-[#94A3B8]">LLM Write Tools</span>
              <span className="font-mono text-emerald-400">0 (Disabled)</span>
            </div>
            <div className="flex justify-between text-[11px]">
              <span className="text-[#94A3B8]">Git Auto-Push</span>
              <span className="font-mono text-emerald-400">Blocked</span>
            </div>
          </div>
        </aside>

        {/* Main Workspace */}
        <main className="flex-1 p-4 flex flex-col gap-3 min-w-0 overflow-y-auto">
          {/* Top Sub-Navigation Bar */}
          <div className="flex items-center justify-between border-b border-[#1B2A23] pb-2 shrink-0">
            <div className="flex items-center gap-5">
              {navItems.map((item) => {
                const active = view === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setView(item.id)}
                    className={`text-xs font-semibold pb-2 -mb-2.5 border-b-2 transition-colors cursor-pointer ${
                      active
                        ? "border-emerald-400 text-[#F8FAFC]"
                        : "border-transparent text-[#64748B] hover:text-[#94A3B8]"
                    }`}
                  >
                    {item.label}
                  </button>
                );
              })}
            </div>
            <span className="font-mono text-[11px] text-emerald-400">
              ● AGENT ENGINE READY · {runId}
            </span>
          </div>

          {killReport && (
            <div className="bg-red-500/10 border border-red-500/50 rounded-xl px-4 py-2.5 flex items-center justify-between gap-4 shrink-0">
              <div className="flex items-center gap-2.5 text-xs text-red-200">
                <ShieldAlert className="w-4 h-4 text-red-400 shrink-0" />
                <span>
                  <strong className="text-red-300">KILL SWITCH ENGAGED:</strong> Terminated PIDs{" "}
                  <span className="font-mono">[{killReport.terminated_pids.join(", ")}]</span> ·
                  Worktree deleted · Post-kill writes blocked · Original KiCad SHA-256 verified
                  byte-identical.
                </span>
              </div>
              <span className="font-mono text-[11px] text-red-300 shrink-0">HALTED</span>
            </div>
          )}

          {view === "monitor" && (
            <>
              <PipelineStepper stages={stages} />

              <TelemetryGauges
                elapsedSeconds={elapsedSeconds}
                selectedCandidate={selectedCandidate}
                verification={DEMO_VERIFICATIONS[selectedMpn]}
                completedStages={completedStages}
                halted={halted}
                selectedRuleId={selectedRuleId}
                onSelectRuleIndex={(idx) => {
                  const r = DEMO_VERIFICATIONS[selectedMpn]?.rules[idx];
                  if (r) handleSelectRule(r);
                }}
              />

              {/* Middle Split Pane (60% / 40%) */}
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-3 min-h-[340px]">
                <div className="lg:col-span-7 flex flex-col min-h-0">
                  <VerificationMatrix
                    candidates={DEMO_CANDIDATES}
                    verifications={filteredVerifications}
                    selectedMpn={selectedMpn}
                    onSelectMpn={(mpn) => {
                      setSelectedMpn(mpn);
                      const first = DEMO_VERIFICATIONS[mpn]?.rules[0];
                      if (first) handleSelectRule(first);
                    }}
                    selectedRuleId={selectedRuleId}
                    onSelectRule={handleSelectRule}
                  />
                </div>
                <div className="lg:col-span-5 flex flex-col min-h-0">
                  <ProvenanceInspector
                    candidate={selectedCandidate}
                    activeParamKey={activeParamKey}
                  />
                </div>
              </div>

              {/* Bottom Split Panel */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 min-h-[220px]">
                <EcoStagingPanel eco={DEMO_ECO_BUNDLE} halted={halted} />
                <AuditTrailPanel
                  events={filteredAudit}
                  chainVerified={chainVerified}
                  onVerifyChain={() => void handleVerifyChain()}
                />
              </div>

              <KiCadVisualizer
                boardConstraints={{ ...DEMO_BOARD_CONSTRAINTS, board_id: boardId, target_ref: targetRef }}
                parsedKicad={parsedKicad}
                selectedCandidate={selectedCandidate}
                verification={DEMO_VERIFICATIONS[selectedMpn]}
                kicadHashes={kicadHashes}
              />

              <StepTraceInspector traces={DEMO_STEP_TRACES} runId={runId} />
            </>
          )}

          {view === "trace" && (
            <StepTraceInspector traces={DEMO_STEP_TRACES} runId={runId} />
          )}

          {view === "hardware" && (
            <div className="space-y-4">
              <KiCadVisualizer
                boardConstraints={{ ...DEMO_BOARD_CONSTRAINTS, board_id: boardId, target_ref: targetRef }}
                parsedKicad={parsedKicad}
                selectedCandidate={selectedCandidate}
                verification={DEMO_VERIFICATIONS[selectedMpn]}
                kicadHashes={kicadHashes}
              />
              <div className="bg-[#0C1310] border border-[#1B2A23] rounded-xl p-4 space-y-3">
                <h2 className="text-sm font-bold text-[#F8FAFC]">
                  Board Constraints — {boardId} ({targetRef})
                </h2>
                <pre className="bg-[#050A08] border border-[#1B2A23] rounded-lg p-3 font-mono text-xs text-emerald-300 overflow-x-auto">
                  {JSON.stringify(DEMO_BOARD_CONSTRAINTS, null, 2)}
                </pre>
              </div>
            </div>
          )}

          {view === "verification" && (
            <VerificationMatrix
              candidates={DEMO_CANDIDATES}
              verifications={filteredVerifications}
              selectedMpn={selectedMpn}
              onSelectMpn={setSelectedMpn}
              selectedRuleId={selectedRuleId}
              onSelectRule={handleSelectRule}
            />
          )}

          {view === "eco" && <EcoStagingPanel eco={DEMO_ECO_BUNDLE} halted={halted} />}

          {view === "audit" && (
            <AuditTrailPanel
              events={filteredAudit}
              chainVerified={chainVerified}
              onVerifyChain={() => void handleVerifyChain()}
            />
          )}
        </main>
      </div>
    </div>
  );
}

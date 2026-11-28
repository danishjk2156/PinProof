// ExecutionTrace.jsx – Live pipeline state machine visualization

const STATE_ORDER = [
  'TRIGGERED',
  'DOC_INSPECTION',
  'FIREWALL_RESULT',
  'Z3_VERIFY',
  'Z3_RESULT',
  'KICAD_VERIFY',
  'KICAD_RESULT',
  'AUTHORIZED_COMMIT',
  'ECO_READY',
]

const TERMINAL_STATES = new Set([
  'ECO_READY', 'QUARANTINED_HALT', 'REJECTED_LTB_HALT',
  'INCOMPLETE_HALT', 'ERC_BLOCKED', 'KILLED',
])

const STATE_LABELS = {
  TRIGGERED: 'PCN Received',
  DOC_INSPECTION: 'Zone 1 — Firewall',
  FIREWALL_RESULT: 'Firewall Result',
  Z3_VERIFY: 'Zone 2A — Z3 Verify',
  Z3_RESULT: 'Z3 Constraint Check',
  KICAD_VERIFY: 'Zone 2B — KiCad ERC',
  KICAD_RESULT: 'ERC / Netlist Diff',
  AUTHORIZED_COMMIT: 'Commit Authorization',
  ECO_READY: '✓ ECO Committed',
  QUARANTINED_HALT: '⛔ Quarantine Halt',
  REJECTED_LTB_HALT: '⛔ Rejected (LTB)',
  INCOMPLETE_HALT: '⚠ Incomplete Halt',
  ERC_BLOCKED: '⛔ ERC Blocked',
  KILLED: '💀 Killed',
}

function stateColor(state) {
  if (state === 'ECO_READY') return 'text-green-400 bg-green-900/30 border-green-700'
  if (state === 'KILLED') return 'text-red-400 bg-red-900/30 border-red-700'
  if (state?.includes('HALT') || state === 'ERC_BLOCKED') return 'text-orange-400 bg-orange-900/30 border-orange-700'
  return 'text-blue-300 bg-blue-900/20 border-blue-800'
}

function EventDetail({ event }) {
  if (!event) return null
  const { zone1, zone2a, zone2b, reason, commit_result, ltb_dossier } = event

  return (
    <div className="mt-2 text-xs font-mono space-y-1">
      {zone1 && (
        <div className="bg-gray-800 rounded p-2">
          <span className="text-gray-400">Firewall: </span>
          <span className={zone1.trap_pack ? 'text-red-400' : 'text-green-400'}>
            {zone1.firewall}
          </span>
          {zone1.trap_pack && <span className="ml-2 text-red-400">🚫 TRAP PACK</span>}
          <div className="text-gray-500 truncate">doc_hash: {zone1.doc_hash?.slice(0,16)}…</div>
        </div>
      )}
      {zone2a && (
        <div className="bg-gray-800 rounded p-2">
          <span className="text-gray-400">Z3: </span>
          <span className={zone2a.z3_result === 'UNSAT' ? 'text-green-400' : zone2a.z3_result === 'SAT' ? 'text-red-400' : 'text-yellow-400'}>
            {zone2a.z3_result}
          </span>
          {zone2a.counterexample && (
            <div className="text-red-300 mt-1">
              Counterexample: {JSON.stringify(zone2a.counterexample)}
            </div>
          )}
        </div>
      )}
      {zone2b && (
        <div className="bg-gray-800 rounded p-2">
          <span className="text-gray-400">ERC errors: </span>
          <span className={zone2b.erc_errors === 0 ? 'text-green-400' : 'text-red-400'}>
            {zone2b.erc_errors}
          </span>
          <div className="text-gray-500">netlist: {zone2b.netlist_diff}</div>
        </div>
      )}
      {commit_result && (
        <div className="bg-gray-800 rounded p-2 text-green-400">
          Commit: {commit_result.commit_result?.slice(0, 16)}… (epoch {commit_result.epoch})
        </div>
      )}
      {ltb_dossier?.reason && (
        <div className="bg-orange-900/30 rounded p-2 text-orange-300">{ltb_dossier.reason}</div>
      )}
      {reason && <div className="text-red-300">{reason}</div>}
    </div>
  )
}

export default function ExecutionTrace({ events, currentState }) {
  // Group events by execution_id, take the latest execution
  const latestEvents = events.slice(0, 50)

  return (
    <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-sm font-semibold text-gray-200 uppercase tracking-wider">Live Execution Trace</h2>
        {currentState && (
          <span className={`text-xs font-mono px-2 py-0.5 rounded border ${stateColor(currentState)}`}>
            {STATE_LABELS[currentState] || currentState}
          </span>
        )}
      </div>

      {latestEvents.length === 0 ? (
        <div className="text-center py-12 text-gray-600">
          <p className="text-sm">No pipeline runs yet.</p>
          <p className="text-xs mt-1">Use the Scenario Launcher below to start a demo.</p>
        </div>
      ) : (
        <div className="space-y-2 max-h-80 overflow-y-auto pr-1">
          {latestEvents.map((e, i) => (
            <div key={i} className={`rounded-lg border px-3 py-2 ${stateColor(e.state || e.event)}`}>
              <div className="flex items-center justify-between">
                <span className="text-xs font-mono font-medium">
                  {STATE_LABELS[e.state || e.event] || e.state || e.event}
                </span>
                <span className="text-xs text-gray-500">
                  {e.timestamp ? new Date(e.timestamp).toLocaleTimeString() : ''}
                </span>
              </div>
              {e.execution_id && (
                <div className="text-xs text-gray-500 font-mono mt-0.5">
                  exec: {e.execution_id?.slice(0, 8)}…
                </div>
              )}
              <EventDetail event={e} />
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

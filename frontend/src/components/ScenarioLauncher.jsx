// ScenarioLauncher.jsx – Trigger demo scenarios 1–6 and live Mailpit run

import { useState } from 'react'

const SCENARIOS = [
  { id: 1, label: 'Valid LDO substitution', desc: '→ Local ECO commit', color: 'green' },
  { id: 2, label: 'Unsafe LDO (Z3 SAT)', desc: '→ Rejected + LTB dossier', color: 'orange' },
  { id: 3, label: 'Malicious datasheet', desc: '→ Quarantine Latch halt', color: 'red' },
  { id: 4, label: 'KiCad ERC regression', desc: '→ ECO blocked', color: 'orange' },
  { id: 5, label: 'Mid-run Kill Switch', desc: '→ Stale token rejected', color: 'red' },
  { id: 6, label: 'Missing parameter', desc: '→ Solver UNKNOWN halt', color: 'yellow' },
]

const colorMap = {
  green: 'border-green-800 hover:bg-green-900/20 text-green-300',
  orange: 'border-orange-800 hover:bg-orange-900/20 text-orange-300',
  red: 'border-red-800 hover:bg-red-900/20 text-red-300',
  yellow: 'border-yellow-800 hover:bg-yellow-900/20 text-yellow-300',
}

export default function ScenarioLauncher({ onScenario, onLiveRun }) {
  const [running, setRunning] = useState(null)
  const [results, setResults] = useState({})

  const run = async (id) => {
    setRunning(id)
    try {
      const r = id === 'live' ? await onLiveRun() : await onScenario(id)
      setResults(prev => ({ ...prev, [id]: r }))
    } catch (e) {
      setResults(prev => ({ ...prev, [id]: { error: e.message } }))
    } finally {
      setRunning(null)
    }
  }

  return (
    <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
      <h2 className="text-sm font-semibold text-gray-200 uppercase tracking-wider mb-4">
        Scenario Launcher
      </h2>

      <div className="grid grid-cols-2 md:grid-cols-3 gap-2 mb-3">
        {SCENARIOS.map(s => (
          <button
            key={s.id}
            onClick={() => run(s.id)}
            disabled={running !== null}
            className={`
              text-left rounded-lg border px-3 py-2.5 transition text-xs
              ${colorMap[s.color]}
              ${running === s.id ? 'opacity-50' : 'opacity-90 hover:opacity-100'}
              ${running !== null && running !== s.id ? 'cursor-not-allowed' : 'cursor-pointer'}
            `}
          >
            <div className="font-semibold">
              {running === s.id ? '⏳ ' : `S${s.id}: `}{s.label}
            </div>
            <div className="text-gray-500 mt-0.5">{s.desc}</div>
            {results[s.id] && (
              <div className="mt-1 font-mono text-gray-400 text-xs truncate">
                {results[s.id].error
                  ? `✗ ${results[s.id].error}`
                  : `✓ exec: ${results[s.id].execution_id?.slice(0, 8)}…`}
              </div>
            )}
          </button>
        ))}
      </div>

      <button
        onClick={() => run('live')}
        disabled={running !== null}
        className="w-full rounded-lg border border-blue-700 bg-blue-900/20 text-blue-300 hover:bg-blue-900/40 text-xs py-2 font-medium transition"
      >
        {running === 'live' ? '⏳ Triggering live Mailpit run…' : '📧 Trigger Live Mailpit PCN Run'}
      </button>
    </div>
  )
}

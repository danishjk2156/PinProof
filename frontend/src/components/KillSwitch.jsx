// KillSwitch.jsx – Prominent one-click Kill Switch with epoch display

import { useState } from 'react'

export default function KillSwitch({ epoch, onKill, onReset }) {
  const [confirming, setConfirming] = useState(false)
  const [loading, setLoading] = useState(false)
  const [result, setResult] = useState(null)

  const handleKillClick = () => {
    if (!confirming) {
      setConfirming(true)
      setTimeout(() => setConfirming(false), 4000)
      return
    }
    setConfirming(false)
    doKill()
  }

  const doKill = async () => {
    setLoading(true)
    try {
      const r = await onKill()
      setResult(r)
    } catch (e) {
      setResult({ error: e.message })
    } finally {
      setLoading(false)
    }
  }

  const handleReset = async () => {
    await onReset()
    setResult(null)
  }

  return (
    <div className="bg-gray-900 border border-red-900/50 rounded-xl p-5">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 className="text-sm font-semibold text-gray-200 uppercase tracking-wider mb-1">
            Kill Switch
          </h2>
          <p className="text-xs text-gray-400 max-w-sm">
            Atomically increments the global epoch, invalidates all in-flight capability tokens,
            cancels active workers, and triggers branch cleanup.
          </p>
          {epoch !== null && (
            <div className="mt-2 text-xs font-mono text-gray-500">
              Current epoch: <span className="text-blue-400">{epoch}</span>
            </div>
          )}
        </div>

        <div className="flex flex-col items-end gap-2 shrink-0">
          <button
            onClick={handleKillClick}
            disabled={loading}
            className={`
              px-6 py-3 rounded-lg font-bold text-sm transition-all duration-150 shadow-lg
              ${confirming
                ? 'bg-red-500 ring-2 ring-red-300 ring-offset-2 ring-offset-gray-900 scale-105'
                : 'bg-red-700 hover:bg-red-600 active:scale-95'}
              ${loading ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'}
              text-white
            `}
          >
            {loading ? '⏳ Killing…' : confirming ? '⚡ CONFIRM KILL' : '🛑 Kill Switch'}
          </button>
          {result && !result.error && (
            <button
              onClick={handleReset}
              className="text-xs text-gray-400 hover:text-white underline"
            >
              Reset kill switch
            </button>
          )}
        </div>
      </div>

      {confirming && (
        <div className="mt-3 text-xs text-red-400 font-mono bg-red-900/20 rounded p-2 border border-red-800">
          ⚠ Click again within 4 seconds to confirm. This cannot be undone mid-run.
        </div>
      )}

      {result && (
        <div className={`mt-3 rounded p-3 text-xs font-mono border ${
          result.error
            ? 'bg-red-900/20 border-red-700 text-red-300'
            : 'bg-orange-900/20 border-orange-700 text-orange-300'
        }`}>
          {result.error ? (
            <span>Error: {result.error}</span>
          ) : (
            <div className="space-y-1">
              <div>✓ Kill switch triggered</div>
              <div>New epoch: <span className="text-white">{result.new_epoch}</span></div>
              <div>Killed executions: {result.killed_executions?.length ?? 0}</div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

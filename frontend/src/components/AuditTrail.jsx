// AuditTrail.jsx – Live SHA-256 audit trail with chain integrity verification

import { useState, useEffect, useCallback } from 'react'

const API = ''

function truncate(hash, n = 12) {
  if (!hash) return ''
  return hash.slice(0, n) + '…'
}

export default function AuditTrail() {
  const [entries, setEntries] = useState([])
  const [verifyResult, setVerifyResult] = useState(null)
  const [loading, setLoading] = useState(false)
  const [verifying, setVerifying] = useState(false)
  const [autoRefresh, setAutoRefresh] = useState(true)

  const fetchLogs = useCallback(async () => {
    setLoading(true)
    try {
      const r = await fetch(`${API}/audit/logs`)
      const data = await r.json()
      setEntries((data.entries || []).reverse())
    } catch {}
    setLoading(false)
  }, [])

  const verifyChain = useCallback(async () => {
    setVerifying(true)
    try {
      const r = await fetch(`${API}/audit/verify`)
      const data = await r.json()
      setVerifyResult(data)
    } catch (e) {
      setVerifyResult({ error: e.message })
    }
    setVerifying(false)
  }, [])

  useEffect(() => {
    fetchLogs()
  }, [])

  useEffect(() => {
    if (!autoRefresh) return
    const id = setInterval(fetchLogs, 3000)
    return () => clearInterval(id)
  }, [autoRefresh, fetchLogs])

  const eventTypeColor = (type) => {
    if (type?.includes('KILL')) return 'text-red-400'
    if (type?.includes('ECO_COMMITTED') || type?.includes('READY')) return 'text-green-400'
    if (type?.includes('HALT') || type?.includes('BLOCKED')) return 'text-orange-400'
    if (type?.includes('STARTUP')) return 'text-purple-400'
    return 'text-blue-300'
  }

  return (
    <div className="bg-gray-900 border border-gray-800 rounded-xl p-5 flex flex-col gap-4 h-full">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold text-gray-200 uppercase tracking-wider">
          Audit Trail
        </h2>
        <div className="flex gap-2">
          <label className="flex items-center gap-1 text-xs text-gray-400 cursor-pointer">
            <input
              type="checkbox"
              checked={autoRefresh}
              onChange={e => setAutoRefresh(e.target.checked)}
              className="accent-blue-500"
            />
            Auto
          </label>
          <button
            onClick={fetchLogs}
            disabled={loading}
            className="text-xs text-gray-400 hover:text-white px-2 py-0.5 rounded border border-gray-700 hover:border-gray-500"
          >
            {loading ? '…' : '↻'}
          </button>
        </div>
      </div>

      {/* Verify Chain */}
      <div>
        <button
          onClick={verifyChain}
          disabled={verifying}
          className="w-full text-xs font-mono px-3 py-2 rounded-lg border border-blue-700 bg-blue-900/20 text-blue-300 hover:bg-blue-900/40 transition"
        >
          {verifying ? '⏳ Verifying…' : '🔐 Verify Chain Integrity'}
        </button>
        {verifyResult && (
          <div className={`mt-2 rounded p-2 text-xs font-mono border ${
            verifyResult.valid
              ? 'bg-green-900/20 border-green-700 text-green-400'
              : 'bg-red-900/20 border-red-700 text-red-400'
          }`}>
            {verifyResult.valid ? (
              <span>✓ VALID — {verifyResult.checked_entries} entries verified</span>
            ) : verifyResult.error ? (
              <span>Error: {verifyResult.error}</span>
            ) : (
              <span>✗ INVALID — chain broken at entry #{verifyResult.broken_at}</span>
            )}
          </div>
        )}
      </div>

      {/* Entries */}
      <div className="flex-1 overflow-y-auto space-y-1.5 max-h-[600px]">
        {entries.length === 0 ? (
          <div className="text-center py-8 text-gray-600 text-xs">No audit entries yet.</div>
        ) : (
          entries.map((e, i) => (
            <div key={e.id} className="bg-gray-800/60 rounded-lg px-3 py-2 text-xs border border-gray-700/50">
              <div className="flex items-center justify-between gap-2">
                <span className={`font-mono font-medium truncate ${eventTypeColor(e.event_type)}`}>
                  {e.event_type}
                </span>
                <span className="text-gray-500 shrink-0">#{e.id}</span>
              </div>
              <div className="mt-1 font-mono text-gray-500 space-y-0.5">
                <div className="flex gap-2">
                  <span className="text-gray-600">hash:</span>
                  <span className="text-gray-400">{truncate(e.entry_hash)}</span>
                </div>
                <div className="flex gap-2">
                  <span className="text-gray-600">prev:</span>
                  <span className="text-gray-500">{truncate(e.prev_hash)}</span>
                </div>
                {e.execution_id && (
                  <div className="flex gap-2">
                    <span className="text-gray-600">exec:</span>
                    <span className="text-gray-500">{e.execution_id.slice(0, 8)}…</span>
                  </div>
                )}
                <div className="text-gray-600">
                  {new Date(e.timestamp_iso).toLocaleTimeString()}
                </div>
              </div>
            </div>
          ))
        )}
      </div>

      <div className="text-xs text-gray-600 font-mono text-right">
        {entries.length} entries
      </div>
    </div>
  )
}

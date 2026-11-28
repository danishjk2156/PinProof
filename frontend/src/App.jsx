import { useState, useEffect, useRef, useCallback } from 'react'
import ExecutionTrace from './components/ExecutionTrace.jsx'
import KillSwitch from './components/KillSwitch.jsx'
import AuditTrail from './components/AuditTrail.jsx'
import ScenarioLauncher from './components/ScenarioLauncher.jsx'

const API = ''  // proxied via vite

export default function App() {
  const [events, setEvents] = useState([])
  const [currentState, setCurrentState] = useState(null)
  const [epoch, setEpoch] = useState(null)
  const [killBanner, setKillBanner] = useState(false)
  const [sseConnected, setSseConnected] = useState(false)
  const esRef = useRef(null)

  // Fetch current epoch on mount
  useEffect(() => {
    fetch(`${API}/health`)
      .then(r => r.json())
      .catch(() => null)
  }, [])

  // SSE connection
  useEffect(() => {
    const es = new EventSource(`${API}/events/stream`)
    esRef.current = es

    es.onopen = () => setSseConnected(true)
    es.onerror = () => setSseConnected(false)

    es.onmessage = (e) => {
      try {
        const data = JSON.parse(e.data)
        if (data.event === 'HEARTBEAT' || data.event === 'CONNECTED') return

        setEvents(prev => [data, ...prev].slice(0, 200))

        if (data.state) setCurrentState(data.state)
        if (data.new_epoch !== undefined) {
          setEpoch(data.new_epoch)
          if (data.event === 'KILL_SWITCH_TRIGGERED') {
            setKillBanner(true)
            setTimeout(() => setKillBanner(false), 5000)
          }
        }
      } catch {}
    }

    return () => es.close()
  }, [])

  const triggerKillSwitch = useCallback(async () => {
    const res = await fetch(`${API}/safety/kill-switch`, { method: 'POST' })
    const data = await res.json()
    setEpoch(data.new_epoch)
    setKillBanner(true)
    setTimeout(() => setKillBanner(false), 5000)
    return data
  }, [])

  const resetKillSwitch = useCallback(async () => {
    await fetch(`${API}/safety/reset`, { method: 'POST' })
    setKillBanner(false)
  }, [])

  const triggerScenario = useCallback(async (id) => {
    const res = await fetch(`${API}/demo/scenario/${id}`, { method: 'POST' })
    return res.json()
  }, [])

  const triggerLiveRun = useCallback(async () => {
    const res = await fetch(`${API}/runs/trigger`, { method: 'POST' })
    return res.json()
  }, [])

  return (
    <div className="min-h-screen bg-gray-950 text-gray-100">
      {/* Header */}
      <header className="border-b border-gray-800 bg-gray-900/80 backdrop-blur sticky top-0 z-50">
        <div className="max-w-7xl mx-auto px-6 py-4 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 rounded bg-blue-600 flex items-center justify-center font-bold text-sm">P</div>
            <div>
              <h1 className="text-lg font-semibold tracking-tight">PinProof</h1>
              <p className="text-xs text-gray-400">Autonomous PCB Obsolescence Agent — Safety Console</p>
            </div>
          </div>
          <div className="flex items-center gap-4">
            {/* SSE status */}
            <div className="flex items-center gap-2 text-xs">
              <span className={`w-2 h-2 rounded-full animate-pulse-dot ${sseConnected ? 'bg-green-400' : 'bg-red-500'}`} />
              <span className="text-gray-400">{sseConnected ? 'Live' : 'Disconnected'}</span>
            </div>
            {epoch !== null && (
              <div className="text-xs font-mono bg-gray-800 px-2 py-1 rounded text-blue-400">
                epoch: {epoch}
              </div>
            )}
          </div>
        </div>
      </header>

      {/* Kill Switch Banner */}
      {killBanner && (
        <div className="bg-red-600/90 border-b border-red-500 px-6 py-3 text-center text-sm font-medium animate-pulse">
          ⚡ KILL SWITCH TRIGGERED — All in-flight executions cancelled. Epoch incremented to {epoch}.
          <button onClick={resetKillSwitch} className="ml-4 underline text-red-200 hover:text-white text-xs">Reset</button>
        </div>
      )}

      <main className="max-w-7xl mx-auto px-6 py-8 grid grid-cols-1 xl:grid-cols-3 gap-6">
        {/* Left column: Execution trace + Kill Switch */}
        <div className="xl:col-span-2 flex flex-col gap-6">
          <KillSwitch
            epoch={epoch}
            onKill={triggerKillSwitch}
            onReset={resetKillSwitch}
          />
          <ExecutionTrace events={events} currentState={currentState} />
          <ScenarioLauncher onScenario={triggerScenario} onLiveRun={triggerLiveRun} />
        </div>

        {/* Right column: Audit trail */}
        <div className="xl:col-span-1">
          <AuditTrail />
        </div>
      </main>
    </div>
  )
}

import { useEffect, useState } from 'react'

function wsUrl(path) {
  const p = location.protocol === 'https:' ? 'wss' : 'ws'
  return `${p}://${location.host}${path}`
}
export { wsUrl }

export function useCase() {
  const [kase, setCase] = useState(null)
  useEffect(() => {
    let ws, stop = false, timer
    const open = () => {
      ws = new WebSocket(wsUrl('/ws/case'))
      ws.onmessage = (e) => { const m = JSON.parse(e.data); if (m.type === 'case') setCase(m.case) }
      ws.onclose = () => { if (!stop) timer = setTimeout(open, 1000) }
    }
    open()
    return () => { stop = true; clearTimeout(timer); ws && ws.close() }
  }, [])
  return kase
}

export function useConfig() {
  const [cfg, setCfg] = useState(null)
  useEffect(() => { fetch('/api/config').then(r => r.json()).then(setCfg).catch(() => setCfg({ key_set: false, mode: 'keyless' })) }, [])
  return cfg
}

export function fmtMin(s) {
  if (s == null) return '–'
  const m = Math.max(0, Math.round(s / 60))
  return m <= 0 ? '<1 min' : `${m} min`
}

import React from 'react'
export function ModeBadge({ cfg }) {
  if (!cfg) return null
  return <span className={`badge ${cfg.key_set ? 'ok' : 'warn'}`}>{cfg.key_set ? 'Live voice' : 'Keyless · Live voice: key not set'}</span>
}
export function SimTag({ children = 'simulated source' }) { return <span className="simtag">{children}</span> }
export const PHASES = [
  ['call', 'Call'], ['dispatched', 'Dispatched'], ['on_scene', 'On scene'], ['en_route', 'En route'], ['handover', 'Handover'],
]
export function Timeline({ phase }) {
  const idx = PHASES.findIndex(p => p[0] === phase)
  return <div className="timeline">{PHASES.map(([k, l], i) => <span key={k} className={i < idx ? 'done' : i === idx ? 'now' : ''}>{l}</span>)}</div>
}

// Hold to talk (touch or mouse); the space bar does the same on desktop. Includes the mode switch.
export function TalkControl({ v, compact }) {
  if (v.state !== 'live') return null
  const on = e => { e.preventDefault(); v.talk(true) }
  const off = e => { e.preventDefault(); v.talk(false) }
  return (
    <div className={'talk' + (compact ? ' compact' : '')}>
      {v.ptt && <button className={'ptt' + (v.talking ? ' on' : '')} onPointerDown={on} onPointerUp={off} onPointerLeave={e => v.talking && off(e)}
        onContextMenu={e => e.preventDefault()}>{v.talking ? 'Listening… release to send' : compact ? 'Hold to talk' : 'Hold to talk · or hold Space'}</button>}
      <button className="mode" onClick={() => v.setPtt(!v.ptt)}>{v.ptt ? 'Switch to hands-free' : 'Switch to push-to-talk'}</button>
    </div>
  )
}

// Full demo reset: new case, ambulances back at base, voice sessions closed on every device.
export function ResetButton() {
  const [busy, setBusy] = React.useState(false)
  const go = async () => {
    if (!window.confirm('Reset the demo? This clears the case on every screen and returns ambulances to base.')) return
    setBusy(true)
    try { await fetch('/api/demo/reset', { method: 'POST' }) } finally { setBusy(false) }
  }
  return <button className="reset-btn" onClick={go} disabled={busy}>{busy ? 'Resetting…' : 'Reset demo'}</button>
}

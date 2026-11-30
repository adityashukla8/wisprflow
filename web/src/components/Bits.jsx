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

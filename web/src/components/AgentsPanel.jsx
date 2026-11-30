import { useEffect, useState } from 'react'

// Orchestration view: every agent working on this case, what it is doing, and the handoffs between them.
const AGENTS = [
  { id: 'call', name: 'Call agent', kind: 'voice', where: 'caller line' },
  { id: 'dispatch', name: 'Dispatch', kind: 'background' },
  { id: 'relay', name: 'Relay translator', kind: 'background' },
  { id: 'finder', name: 'Hospital Finder', kind: 'background' },
  { id: 'assistant', name: 'Ambulance Assistant', kind: 'voice', where: 'this tablet' },
  { id: 'vision', name: 'Vision watcher', kind: 'background' },
  { id: 'family', name: 'Family companion', kind: 'voice', where: 'caller line' },
]
const CAPS = [
  ['cap_vitals_capture', 'Vitals capture'],
  ['cap_drug_advisory', 'Drug advisory'],
  ['cap_vision_guidance', 'Vision guidance'],
  ['cap_documentation', 'Documentation'],
]
const NAME = Object.fromEntries(AGENTS.map(a => [a.id, a.name]))
const RECENT_S = 8

export default function AgentsPanel({ c }) {
  const [, tick] = useState(0)
  useEffect(() => { const t = setInterval(() => tick(x => x + 1), 1000); return () => clearInterval(t) }, [])
  const now = Date.now() / 1000
  const st = id => c.agents?.[id] || { status: 'idle', detail: '', t: 0 }
  const live = id => { const s = st(id); return s.status === 'working' && now - s.t > RECENT_S ? 'used' : s.status }
  const handoffs = (c.handoffs || []).slice(-3).reverse()
  return (
    <section className="agents">
      <div className="agents-row">
        <span className="agents-title">Agents</span>
        {AGENTS.map(a => {
          const s = live(a.id)
          return (
            <div key={a.id} className={`agent ${s}`} title={st(a.id).detail}>
              <span className="dot" />
              <span className="an">{a.name}</span>
              <span className="as">{label(s, a)}</span>
              {a.id === 'assistant' && <span className="caps-mini">{CAPS.map(([k, l]) => {
                const cs = st(k), on = cs.t && now - cs.t < RECENT_S, used = cs.t > 0
                return <span key={k} className={'capm' + (on ? ' on' : used ? ' used' : '')}>{l}</span>
              })}</span>}
            </div>)
        })}
      </div>
      <div className="handoffs">
        {handoffs.length === 0 ? <span className="muted">Handoffs between agents appear here</span> :
          handoffs.map((h, i) => <span key={h.t + i} className={'ho' + (i === 0 && now - h.t < RECENT_S ? ' fresh' : '')}>
            <b>{NAME[h.from] || h.from}</b> → <b>{NAME[h.to] || h.to}</b> · {h.text}</span>)}
      </div>
    </section>
  )
}

function label(s, a) {
  return ({ speaking: 'speaking', listening: 'listening', working: 'working', watching: 'watching', done: 'done', used: 'standby', idle: a.kind === 'voice' ? 'offline' : 'idle' })[s] || s
}

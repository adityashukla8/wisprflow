import { useMemo } from 'react'
import CameraPanel from '../components/CameraPanel.jsx'
import MapView from '../components/MapView.jsx'
import Orb from '../components/Orb.jsx'
import { ModeBadge, SimTag, Timeline } from '../components/Bits.jsx'
import { useCase, useConfig, fmtMin } from '../lib/useCase.js'
import { useVoice } from '../lib/useVoice.js'

const VITAL_ORDER = ['bp', 'pulse', 'spo2', 'gcs', 'pupils', 'respiratory rate', 'temperature', 'blood sugar']

function Vitals({ vitals, scribe }) {
  const latest = {}
  vitals.forEach(v => { const k = v.name.toLowerCase(); (latest[k] = latest[k] || []).push(v) })
  const keys = [...VITAL_ORDER.filter(k => latest[k]), ...Object.keys(latest).filter(k => !VITAL_ORDER.includes(k))]
  const missing = VITAL_ORDER.filter(k => !latest[k])
  const now = Date.now() / 1000
  return (
    <section className="panel">
      <header>Vitals <span className={`pill ${scribe.state}`}>{({ idle: 'waiting', listening: 'Scribe listening', reading_back: 'reading back', confirmed: 'confirmed · sent' })[scribe.state]}</span></header>
      <div className="vitals">
        {keys.map(k => { const arr = latest[k], v = arr[arr.length - 1]; return (
          <div key={k} className={`vital ${v.confirmed ? 'ok' : 'unconf'}`}>
            <span className="vn">{v.name}</span><span className="vv">{v.value}</span>
            <span className="vt">{Math.round((now - v.t) / 60)}m{arr.length > 1 ? ` · ${arr.length}×` : ''}</span>
          </div>) })}
        {missing.map(k => <div key={k} className="vital miss"><span className="vn">{k}</span><span className="vv">not taken</span></div>)}
      </div>
    </section>
  )
}

function Finder({ finder }) {
  const all = finder.ranking.map(h => ({ ...h, call: [...finder.calls].reverse().find(c => c.id === h.id) }))
  const rows = finder.state === 'accepted' ? all.filter(h => h.call) : all
  const hidden = all.length - rows.length
  return (
    <section className="panel">
      <header>Nearby hospitals <SimTag /></header>
      {finder.state === 'idle' ? <div className="muted">Starts when the crew reaches the patient</div> :
        <div className="hlist">{rows.map(h => {
          const st = h.call?.status || (finder.pending === h.id ? 'sent' : 'queued')
          return <div key={h.id} className={`hrow ${st}`}><span className="hn">{h.name}</span><span className="he">{h.eta_min} min</span>
            <span className={`hs ${st}`}>{({ sent: 'request sent', accepted: 'accepted', rejected: 'rejected', skipped: 'not listed', queued: '—' })[st]}</span>
            {h.call?.reason && st !== 'accepted' && <span className="hr">{h.call.reason}</span>}
            {st === 'accepted' && h.call?.bay && <span className="hr">{h.call.bay}</span>}</div>
        })}{hidden > 0 && <div className="muted small">{hidden} more nearby, not contacted</div>}</div>}
    </section>
  )
}

function Coach({ coach }) {
  const notes = coach.notes.slice(-4).reverse()
  return (
    <section className="panel grow">
      <header>Coach {coach.active ? <span className="pill listening">on</span> : <span className="pill idle">off</span>}</header>
      {coach.active && coach.last_look && <div className="look"><span>Sees</span> {coach.last_look.saw}</div>}
      {notes.length === 0 ? <div className="muted">{coach.active ? 'Watching the camera and listening' : 'Starts en route'}</div> :
        notes.map((n, i) => <div key={i} className={`note ${n.kind}`}><div>{n.text}</div>{n.source && <a href={n.url} target="_blank" rel="noreferrer" className="src">{n.protocol_id} · {n.source}</a>}{n.saw && <div className="saw">seen: {n.saw}</div>}</div>)}
    </section>
  )
}

function Scene({ c }) {
  const t = Object.entries(c.triage || {})
  const acc = c.finder.accepted
  return (
    <section className="scene">
      <MapView gps={c.gps} candidates={c.candidates || []} pin={c.pin} unit={c.unit}
        hospitals={(c.finder.ranking || []).map(h => ({ ...h, status: acc?.id === h.id ? 'destination' : '' }))} destination={acc} />
      <div className="triage-card">
        <header>Patient · from the caller <span className="muted small">camera starts when you leave for hospital</span></header>
        {t.length === 0 ? <div className="muted">Waiting for the caller's details</div> :
          <dl>{t.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v.value}</dd></div>)}</dl>}
      </div>
    </section>
  )
}

export default function Crew() {
  const kase = useCase(), cfg = useConfig()
  const v = useVoice('crew')
  const c = kase
  const feed = useMemo(() => (c?.transcript || []).filter(l => l.role === 'caller' || l.role === 'caller->crew' || l.role === 'crew->caller').slice(-3), [c])
  if (!c) return <div className="loading">Connecting…</div>
  const u = c.unit, acc = c.finder.accepted
  const live = v.state === 'live'
  return (
    <div className="crew">
      <header className="crew-head">
        <div className="ch-left"><span className="brand">{u?.id || 'Unit'}</span><span className="case">Case {c.id}</span>
          <span className="chief">{c.triage?.complaint?.value || 'Awaiting call'}</span></div>
        <Timeline phase={c.phase} />
        <div className="ch-right">
          {acc ? <span className="dest">→ {acc.name}{acc.bay ? ` · ${acc.bay}` : ''}</span> : c.pin ? <span className="dest">Scene: near {c.pin.label}</span> : null}
          {u && <span className="eta">{fmtMin(u.eta_s)}</span>}
          <ModeBadge cfg={cfg} />
          {live ? <Orb state="live" level={v.level} speaking={v.speaking} /> :
            <button className="mic-btn" onClick={v.start} disabled={cfg && !cfg.key_set}>{cfg && !cfg.key_set ? 'key not set' : 'Start voice'}</button>}
        </div>
      </header>
      <main className="crew-main">
        {['en_route', 'handover'].includes(c.phase) ? (
          <CameraPanel active={c.coach.active || c.phase === 'en_route'} cfg={cfg} voice={v.link} frames={c.coach.frames}>
            {c.coach.notes.length > 0 && c.coach.active && <div className="cam-note">{c.coach.notes[c.coach.notes.length - 1].text}</div>}
          </CameraPanel>) : <Scene c={c} />}
        <div className="crew-side">
          <Vitals vitals={c.vitals} scribe={c.scribe} />
          <Finder finder={c.finder} />
          <Coach coach={c.coach} />
        </div>
      </main>
      <footer className="crew-foot">
        <div className="feed">{feed.length === 0 ? <span className="muted">Caller line: details stream here</span> : feed.map(l => (
          <div key={l.id} className="feed-line"><b>{l.role === 'crew->caller' ? 'You asked' : 'Caller'}</b> {l.translations?.crew || l.text}</div>))}</div>
        <div className="you">{v.said ? <span><b>Assistant:</b> {v.said}</span> : v.heard ? <span><b>Heard:</b> {v.heard}</span> : null}</div>
      </footer>
    </div>
  )
}

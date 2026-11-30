import { useMemo, useState, useEffect } from 'react'
import CameraPanel from '../components/CameraPanel.jsx'
import MapView from '../components/MapView.jsx'
import AgentsPanel from '../components/AgentsPanel.jsx'
import Orb from '../components/Orb.jsx'
import { ModeBadge, SimTag, Timeline, TalkControl, ResetButton } from '../components/Bits.jsx'
import { ensureTabCapture } from '../lib/capture.js'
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
      </div>
      {missing.length > 0 && <div className="vmiss">Not taken: {missing.join(', ')}</div>}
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

const CAPS = [
  ['drug_advisory', 'Drug advisory'],
  ['vision_guidance', 'Vision guidance'],
  ['vitals_capture', 'Vitals capture'],
  ['documentation', 'Documentation'],
]
const CAP_LABEL = Object.fromEntries(CAPS)

function Assistant({ c }) {
  const coach = c.coach
  const notes = coach.notes.slice(-4).reverse()
  const used = new Set(coach.notes.map(n => n.kind))
  if (c.vitals.length) used.add('vitals_capture')
  if (c.document) used.add('documentation')
  return (
    <section className="panel grow">
      <header>AI Ambulance Assistant {coach.active ? <span className="pill listening">on</span> : <span className="pill idle">{c.phase === 'handover' ? 'done' : 'standby'}</span>}</header>
      <div className="caps">{CAPS.map(([k, l]) => <span key={k} className={'cap' + (used.has(k) ? ' used' : '')}>{l}</span>)}</div>
      {coach.camera_on && coach.active && coach.last_look && <div className="look"><span>Sees</span> {coach.last_look.saw}</div>}
      {notes.length === 0 ? <div className="muted">{coach.active ? (coach.camera_on ? 'Watching the patient and listening' : 'Listening · camera not shared yet') : 'Guidance starts on the way to hospital'}</div> :
        notes.map((n, i) => <div key={i} className={`note ${n.kind}`}>
          <div className="note-cat">{CAP_LABEL[n.kind] || n.kind}</div>
          <div>{n.text}</div>
          {n.source && <a href={n.url} target="_blank" rel="noreferrer" className="src">As per {n.source} · {n.protocol_id}</a>}
          {n.saw && <div className="saw">seen: {n.saw}</div>}</div>)}
    </section>
  )
}

function DocumentView({ doc }) {
  const [open, setOpen] = useState(true)
  useEffect(() => { setOpen(doc.status !== 'sent') }, [doc.status])
  if (!open) return (
    <button className="doc-chip" onClick={() => setOpen(true)}>Handover document · confirmed · sent{doc.sent_to ? ' to ' + doc.sent_to : ''} · view</button>)
  const rows = [['Patient', doc.one_line], ['History', doc.history], ['Findings', doc.findings], ['Treatment', doc.treatment], ['Advisories', doc.advisories]]
    .filter(([, v]) => v && (typeof v === 'string' ? v.trim() : true))
  return (
    <div className="doc-view">
      <header><span>Patient handover document{doc.status === 'sent' && <button className="doc-x" onClick={() => setOpen(false)}>hide</button>}</span>
        <span className={'pill ' + (doc.status === 'sent' ? 'confirmed' : 'reading_back')}>{doc.status === 'sent' ? `confirmed · sent${doc.sent_to ? ' to ' + doc.sent_to : ''}` : 'draft · awaiting crew confirmation'}</span></header>
      <dl>{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{typeof v === 'string' ? v : JSON.stringify(v)}</dd></div>)}
        {doc.missing?.length > 0 && <div><dt>Missing</dt><dd className="miss">{doc.missing.join(', ')}</dd></div>}
        {doc.summary && !doc.one_line && <div><dt>Summary</dt><dd>{doc.summary}</dd></div>}</dl>
    </div>
  )
}

async function allowCamera() {
  ensureTabCapture()
  await fetch('/api/camera/on', { method: 'POST' })
}

function Scene({ c }) {
  const t = Object.entries(c.triage || {})
  const acc = c.finder.accepted
  return (
    <section className="scene">
      <MapView gps={c.gps} candidates={c.candidates || []} pin={c.pin} unit={c.unit}
        hospitals={(c.finder.ranking || []).map(h => ({ ...h, status: acc?.id === h.id ? 'destination' : '' }))} destination={acc} />
      <div className="triage-card">
        <header>Patient · from the caller <span className="muted small">{acc ? 'hospital locked · the assistant can watch the patient camera' : 'camera available once a hospital is locked'}</span></header>
        {t.length === 0 ? <div className="muted">Waiting for the caller's details</div> :
          <dl>{t.map(([k, v]) => <div key={k}><dt>{k.replace('_', ' ')}</dt><dd>{v.value}</dd></div>)}</dl>}
        {acc && <button className="cam-allow" onClick={allowCamera}>Allow assistant to watch the patient camera</button>}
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
          <ResetButton />
          <ModeBadge cfg={cfg} />
          {live && <Orb state="live" level={v.level} speaking={v.speaking} />}
        </div>
      </header>
      <AgentsPanel c={c} />
      <main className="crew-main">
        <div className="crew-left">
          {c.coach.camera_on ? (
            <CameraPanel active={!!c.coach.camera_on} cfg={cfg} voice={v.link} frames={c.coach.frames}>
              {c.coach.notes.length > 0 && c.coach.active && <div className="cam-note"><b>{CAP_LABEL[c.coach.notes[c.coach.notes.length - 1].kind] || ''}</b> {c.coach.notes[c.coach.notes.length - 1].text}</div>}
            </CameraPanel>) : <Scene c={c} />}
          {c.document && <DocumentView doc={c.document} />}
        </div>
        <div className="crew-side">
          <Vitals vitals={c.vitals} scribe={c.scribe} />
          <Finder finder={c.finder} />
          <Assistant c={c} />
        </div>
      </main>
      <footer className="crew-foot">
        <div className="feed">{feed.length === 0 ? <span className="muted">Caller line: details stream here</span> : feed.map(l => (
          <div key={l.id} className="feed-line"><b>{l.role === 'crew->caller' ? 'You asked' : 'Caller'}</b> {l.translations?.crew || l.text}</div>))}</div>
        <div className="you"><div className="you-line">{v.said ? <span><b>Assistant:</b> {v.said}</span> : v.heard ? <span><b>Heard:</b> {v.heard}</span> : null}</div>
          {live ? <TalkControl v={v} compact /> :
            <button className="mic-btn" onClick={async () => { v.start(); if (cfg?.camera?.youtube_id) ensureTabCapture() }}
              disabled={(cfg && !cfg.key_set) || v.state === 'connecting'}>
              {cfg && !cfg.key_set ? 'Live voice: key not set' : v.state === 'connecting' ? 'Connecting…' : 'Start voice'}</button>}</div>
      </footer>
    </div>
  )
}

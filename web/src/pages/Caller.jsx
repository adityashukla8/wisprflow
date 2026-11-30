import { useMemo, useState, useEffect } from 'react'
import MapView from '../components/MapView.jsx'
import Orb from '../components/Orb.jsx'
import { ModeBadge, SimTag, TalkControl, ResetButton } from '../components/Bits.jsx'
import { useCase, useConfig, fmtMin } from '../lib/useCase.js'
import { useVoice } from '../lib/useVoice.js'

export default function Caller() {
  const kase = useCase(), cfg = useConfig()
  const v = useVoice('caller')
  const c = kase || {}
  const unit = c.unit
  const acc = c.finder?.accepted
  const family = c.phase === 'en_route' || c.phase === 'handover'

  const [gpsState, setGpsState] = useState(null)
  // a reset from either device ends this session; clear the GPS chip with it
  useEffect(() => { if (v.state === 'idle') setGpsState(null) }, [v.state])
  const call = async () => {
    await fetch('/api/case/reset', { method: 'POST' })
    if (!navigator.geolocation) setGpsState({ text: 'No GPS on this device · using landmarks', bad: true })
    else {
      setGpsState({ text: 'Getting GPS fix…' })
      navigator.geolocation.getCurrentPosition(async p => {
        const r = await fetch('/api/case/gps', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ lat: p.coords.latitude, lon: p.coords.longitude, accuracy: p.coords.accuracy }) }).then(r => r.json()).catch(() => ({}))
        setGpsState(r.used ? { text: `GPS ±${Math.round(p.coords.accuracy)} m · confirming with landmarks`, ok: true }
          : { text: `GPS ${r.km_away ?? '?'} km outside mapped area · using landmarks`, bad: true })
      }, e => setGpsState({ text: (e.code === 1 ? 'GPS permission denied' : 'No GPS fix') + ' · using landmarks', bad: true }),
      { enableHighAccuracy: true, timeout: 8000 })
    }
    v.start()
  }
  const status = useMemo(() => {
    if (!kase) return ''
    if (c.phase === 'handover') return `Arrived at ${acc?.name || 'hospital'}`
    if (family && acc) return `On the way to ${acc.name} · ${fmtMin(unit?.eta_s)}`
    if (c.phase === 'on_scene') return 'Ambulance is with the patient'
    if (unit) return `Ambulance ${unit.id} · arriving in ${fmtMin(unit.eta_s)}`
    if (c.pin) return `Location found near ${c.pin.label} · assigning ambulance`
    if (c.candidates?.length > 1) return `${c.candidates.length} possible spots · narrowing down`
    return v.state === 'live' ? 'Tell us where you are and what happened' : ''
  }, [kase, v.state])
  const live = v.state === 'live'
  const gps = c.gps || null

  return (
    <div className="caller">
      <div className="caller-map">
        <MapView gps={gps} candidates={c.candidates || []} pin={c.pin} unit={unit}
          hospitals={family && acc ? [{ ...acc, status: 'destination' }] : []} destination={family ? acc : null} compact />
        <div className="caller-top"><span className="brand">108 · ResQOS</span><span className="top-r"><ResetButton /><ModeBadge cfg={cfg} /></span></div>
        {gpsState && !c.pin && <div className={'gps-chip' + (gpsState.ok ? ' ok' : gpsState.bad ? ' bad' : '')}>{gpsState.text}</div>}
        {status && <div className="eta-card">{unit && !family && <span className="eta-big">{fmtMin(unit.eta_s)}</span>}<span>{status}</span></div>}
      </div>
      <div className="caller-voice">
        {!live && v.state !== 'connecting' ? (
          <button className="call-btn" onClick={call} disabled={cfg && !cfg.key_set}>
            {cfg && !cfg.key_set ? 'Live voice: key not set' : 'Call 108'}
          </button>
        ) : (
          <>
            <Orb state={v.state} level={v.level} speaking={v.speaking} />
            <div className="cap-agent">{v.said || (v.state === 'connecting' ? 'Connecting…' : 'Listening…')}</div>
            <div className="cap-user">{v.heard}</div>
            <TalkControl v={v} />
            {family && <div className="family-tag">Family updates · facts only</div>}
            <Updates c={c} />
          </>
        )}
        {v.state === 'error' && <div className="err">{v.detail}</div>}
        {!c.pin && <div className="demo-area">Demo area: Kamareddy district, Telangana · describe a nearby village, temple, masjid, school, petrol pump or railway station</div>}
        {unit && <div className="foot"><SimTag>ambulance position: simulated source</SimTag></div>}
      </div>
    </div>
  )
}

// What the caller/family can see of the case: the same record the crew works on.
function Updates({ c }) {
  const u = c.unit, acc = c.finder?.accepted, doc = c.document
  const items = [
    u && `Ambulance ${u.id} assigned`,
    ['on_scene', 'en_route', 'handover'].includes(c.phase) && 'Ambulance crew is with the patient',
    c.finder?.state === 'calling' && 'Finding a hospital that can treat now',
    acc && `${acc.name} confirmed it can take the patient`,
    doc && (doc.status === 'sent' ? `Patient details sent to ${doc.sent_to || 'the hospital'}` : 'Crew is preparing the patient details'),
    c.phase === 'en_route' && 'On the way to hospital',
    c.phase === 'handover' && 'Arrived at the hospital',
  ].filter(Boolean)
  if (!items.length) return null
  return <ul className="updates">{items.slice(-4).map((t, i) => <li key={i}>{t}</li>)}</ul>
}

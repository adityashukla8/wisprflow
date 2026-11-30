import { useEffect, useState } from 'react'
import MapView from '../components/MapView.jsx'
import Orb from '../components/Orb.jsx'
import { ModeBadge, SimTag } from '../components/Bits.jsx'
import { useCase, useConfig, fmtMin } from '../lib/useCase.js'
import { useVoice } from '../lib/useVoice.js'

function pick(key, dflt) { try { return localStorage.getItem(key) || dflt } catch { return dflt } }

export default function Hospital() {
  const kase = useCase(), cfg = useConfig()
  const [list, setList] = useState([])
  const [me, setMe] = useState(pick('resqos.hospital', ''))
  useEffect(() => { fetch('/api/hospitals').then(r => r.json()).then(d => setList(d.hospitals || [])) }, [])
  useEffect(() => { if (me) { try { localStorage.setItem('resqos.hospital', me) } catch {} ; fetch(`/api/desk/${me}/claim`, { method: 'POST' }) } }, [me])
  const v = useVoice('hospital', { hospitalId: me })
  const c = kase
  const mine = list.find(h => h.id === me)
  if (!c) return <div className="loading">Connecting…</div>
  const f = c.finder
  const incoming = f.pending === me
  const accepted = f.accepted?.id === me
  const involved = incoming || accepted || f.calls.some(x => x.id === me)
  const respond = (accept) => fetch(`/api/desk/${me}/respond`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ accept, reason: accept ? 'accepted at desk' : 'refused at desk' }) })
  const doc = c.document
  const live = v.state === 'live'
  return (
    <div className="hosp">
      <header className="hosp-head">
        <span className="brand">ER desk</span>
        <select value={me} onChange={e => setMe(e.target.value)}>
          <option value="">Choose this hospital…</option>
          {list.map(h => <option key={h.id} value={h.id}>{h.name}</option>)}
        </select>
        <SimTag>hospital list: simulated source</SimTag>
        <span className="sp" />
        <ModeBadge cfg={cfg} />
        {live ? <Orb state="live" level={v.level} speaking={v.speaking} /> :
          <button className="mic-btn" onClick={v.start} disabled={!me || (cfg && !cfg.key_set)}>{cfg && !cfg.key_set ? 'key not set' : 'Start voice'}</button>}
      </header>
      <main className="hosp-main">
        <div className="hosp-map">
          <MapView pin={c.pin} unit={involved ? c.unit : null} hospitals={mine ? [{ ...mine, status: accepted ? 'destination' : '' }] : []} destination={accepted ? mine : null} />
          {accepted && c.unit && <div className="eta-card"><span className="eta-big">{fmtMin(c.unit.eta_s)}</span><span>{c.unit.id} · {c.unit.leg === 'to_hospital' ? 'on the way to you' : 'at the scene'}</span></div>}
        </div>
        <div className="hosp-side">
          {incoming && <section className="panel incoming">
            <header>Incoming request · Case {c.id}</header>
            <div className="req">{c.needs.list.length ? `Needs: ${c.needs.list.join(', ')}` : 'Emergency transfer'}<div className="muted">{c.needs.why}</div></div>
            <div className="req-act"><button className="ok" onClick={() => respond(true)}>Accept</button><button className="no" onClick={() => respond(false)}>Refuse</button><span className="muted">or say it</span></div>
          </section>}
          <section className="panel grow">
            <header>Patient {accepted ? <span className="pill confirmed">incoming</span> : null}</header>
            {!involved ? <div className="muted">No request for this hospital yet</div> : <>
              {c.triage && Object.keys(c.triage).length > 0 && <div className="kv">{Object.entries(c.triage).map(([k, x]) => <div key={k}><span>{k}</span><b>{x.value}</b></div>)}</div>}
              {doc && <div className="doc">
                {doc.one_line && <div className="one">{doc.one_line}</div>}
                {['mechanism', 'injuries', 'signs', 'treatment', 'medication'].filter(k => doc[k]).map(k => <div key={k} className="dk"><span>{k}</span><div>{typeof doc[k] === 'string' ? doc[k] : JSON.stringify(doc[k])}</div></div>)}
                {doc.missing?.length > 0 && <div className="dk miss"><span>missing</span><div>{doc.missing.join(', ')}</div></div>}
              </div>}
              {c.vitals.length > 0 && <div className="vitals small">{c.vitals.slice(-8).map((x, i) => <div key={i} className={`vital ${x.confirmed ? 'ok' : 'unconf'}`}><span className="vn">{x.name}</span><span className="vv">{x.value}</span></div>)}</div>}
            </>}
          </section>
          <section className="panel">
            <header>Hospitals contacted</header>
            {f.calls.length === 0 ? <div className="muted">None yet</div> : f.calls.map((x, i) => <div key={i} className={`hrow ${x.status}`}><span className="hn">{x.hospital}</span><span className={`hs ${x.status}`}>{x.status}</span>{x.reason && <span className="hr">{x.reason}</span>}</div>)}
          </section>
        </div>
      </main>
    </div>
  )
}

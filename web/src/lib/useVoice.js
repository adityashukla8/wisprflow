import { useRef, useState, useCallback, useEffect } from 'react'
import { VoiceLink } from './voice.js'

export function useVoice(role, extra = {}) {
  const link = useRef(null)
  const [state, setState] = useState('idle')
  const [heard, setHeard] = useState('')
  const [said, setSaid] = useState('')
  const [level, setLevel] = useState(0)
  const [speaking, setSpeaking] = useState(false)
  const [detail, setDetail] = useState('')
  const wanted = useRef(false)
  const [ptt, setPttState] = useState(() => { try { return localStorage.getItem('resqos.ptt') !== '0' } catch { return true } })
  const [talking, setTalking] = useState(false)
  const start = useCallback(async () => {
    wanted.current = true
    link.current?.stop()
    const v = new VoiceLink({
      role, hospitalId: extra.hospitalId, ptt,
      onStatus: (s, m) => {
        if (s === 'reset') { wanted.current = false; v.stop(); setState('idle'); setHeard(''); setSaid(''); setTalking(false); return }
        setState(s); if (m?.detail) setDetail(m.detail)
        // reconnect if the live session drops while the device is in use
        if ((s === 'closed' || s === 'error') && wanted.current && link.current === v) setTimeout(() => { if (link.current === v) start() }, 1500)
        if (s === 'key_not_set') wanted.current = false
      },
      onHeard: setHeard, onSaid: setSaid,
      onLevel: (k, l) => { if (k === 'in') setLevel(l) },
    })
    link.current = v
    try { await v.start() } catch (e) { setState('error'); setDetail(String(e)) }
  }, [role, extra.hospitalId, ptt])
  const talk = useCallback(on => { link.current?.talk(on); setTalking(on) }, [])
  const setPtt = useCallback(on => {
    try { localStorage.setItem('resqos.ptt', on ? '1' : '0') } catch {}
    setPttState(on)
  }, [])
  // switching mode while live reconnects with the new mode
  useEffect(() => { if (wanted.current) start() }, [ptt])
  // space bar = push to talk on desktop
  useEffect(() => {
    if (!ptt) return
    const down = e => { if (e.code === 'Space' && !e.repeat && !/INPUT|TEXTAREA/.test(e.target.tagName)) { e.preventDefault(); talk(true) } }
    const up = e => { if (e.code === 'Space') { e.preventDefault(); talk(false) } }
    window.addEventListener('keydown', down); window.addEventListener('keyup', up)
    return () => { window.removeEventListener('keydown', down); window.removeEventListener('keyup', up) }
  }, [ptt, talk])
  useEffect(() => {
    const t = setInterval(() => setSpeaking(!!link.current?.speaking()), 120)
    return () => { clearInterval(t); link.current?.stop() }
  }, [])
  return { link, state, heard, said, level, speaking, detail, start, ptt, setPtt, talk, talking }
}

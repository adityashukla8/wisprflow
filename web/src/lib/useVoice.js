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
  const start = useCallback(async () => {
    wanted.current = true
    link.current?.stop()
    const v = new VoiceLink({
      role, hospitalId: extra.hospitalId,
      onStatus: (s, m) => {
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
  }, [role, extra.hospitalId])
  useEffect(() => {
    const t = setInterval(() => setSpeaking(!!link.current?.speaking()), 120)
    return () => { clearInterval(t); link.current?.stop() }
  }, [])
  return { link, state, heard, said, level, speaking, detail, start }
}

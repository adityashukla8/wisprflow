import { useEffect, useRef, useState } from 'react'
import { ensureTabCapture, tabCapture } from '../lib/capture.js'

// Patient camera. Starts only when the case enters en-route (active=true).
// Source: the configured recorded clip, or the device camera if no clip is configured.
// Frames reach the Coach by capturing this panel (tab capture) or the camera stream.
export default function CameraPanel({ active, cfg, voice, frames, children }) {
  const box = useRef(null), playerEl = useRef(null), player = useRef(null), vid = useRef(null)
  const [sharing, setSharing] = useState(false)
  const capture = useRef(null)
  const clip = cfg?.camera?.youtube_id
  // reuse the tab capture granted when voice started
  useEffect(() => { if (active && clip && tabCapture()) { capture.current = tabCapture(); setSharing(true) } }, [active, clip])

  useEffect(() => {
    if (!active) return
    if (clip) {
      const make = () => {
        player.current = new window.YT.Player(playerEl.current, {
          videoId: clip, playerVars: { autoplay: 1, mute: 1, controls: 0, start: cfg.camera.start || 0, end: cfg.camera.end || undefined, modestbranding: 1, rel: 0, playsinline: 1, cc_load_policy: 0, iv_load_policy: 3, disablekb: 1, fs: 0 },
          events: {
            onReady: e => { ['captions', 'cc'].forEach(m => { try { e.target.unloadModule(m) } catch {} }); e.target.playVideo() },
            onApiChange: e => { ['captions', 'cc'].forEach(m => { try { e.target.unloadModule(m) } catch {} }) },
            // loop the configured segment so the end screen never shows
            onStateChange: e => { if (e.data === 0) { e.target.seekTo(cfg.camera.start || 0, true); e.target.playVideo() } },
          },
        })
      }
      if (window.YT?.Player) make()
      else {
        window.onYouTubeIframeAPIReady = make
        const s = document.createElement('script'); s.src = 'https://www.youtube.com/iframe_api'; document.body.appendChild(s)
      }
    } else {
      navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } }).then(st => { vid.current.srcObject = st; vid.current.play(); setSharing(true) }).catch(() => {})
    }
    return () => { try { player.current?.destroy() } catch {} }
  }, [active, clip])

  // send ~1 frame per second while active
  useEffect(() => {
    if (!active || !sharing) return
    const cv = document.createElement('canvas'), ctx = cv.getContext('2d')
    const t = setInterval(() => {
      let src, sx = 0, sy = 0, sw, sh
      if (clip && capture.current) {
        const v = capture.current, r = box.current.getBoundingClientRect()
        const k = v.videoWidth / window.innerWidth
        src = v; sx = r.left * k; sy = r.top * k; sw = r.width * k; sh = r.height * k
      } else if (vid.current?.videoWidth) { src = vid.current; sw = src.videoWidth; sh = src.videoHeight }
      if (!src || !sw) return
      cv.width = 640; cv.height = Math.round(640 * sh / sw)
      ctx.drawImage(src, sx, sy, sw, sh, 0, 0, cv.width, cv.height)
      voice.current?.sendFrame(cv.toDataURL('image/jpeg', 0.7).split(',')[1])
    }, 1000)
    return () => clearInterval(t)
  }, [active, sharing, clip])

  const share = async () => {
    try {
      const v = await ensureTabCapture()
      if (v) { capture.current = v; setSharing(true) }
    } catch {}
  }

  return (
    <div className="cam" ref={box}>
      {!active && <div className="cam-idle"><div className="cam-idle-icon">◉</div>Patient camera starts when the crew allows the assistant to watch</div>}
      {active && clip && <div className="cam-yt"><div ref={playerEl} /></div>}
      {active && !clip && <video ref={vid} className="cam-video" muted playsInline />}
      {active && clip && <Credit c={cfg.camera.credit} id={clip} />}
      {active && <div className={'cam-label' + (clip ? ' below-credit' : '')}>{clip ? 'recorded footage' : 'device camera'} · {sharing ? `assistant analysing · ${frames || 0} frames` : 'not shared with the assistant'}</div>}
      {active && clip && !sharing && <button className="cam-share below-credit" onClick={share}>Share camera with the assistant</button>}
      {children}
    </div>
  )
}

function Credit({ c, id }) {
  const url = c?.url || `https://www.youtube.com/watch?v=${id}`
  return (
    <div className="cam-credit">
      <div>Footage: <a href={url} target="_blank" rel="noreferrer">{c?.title || 'YouTube video'}</a>
        {c?.author && <> · <a href={c.author_url || url} target="_blank" rel="noreferrer">{c.author}</a></>} (YouTube)</div>
      <div className="cam-credit-note">Embedded with the YouTube player from a publicly available video, for a non-commercial demo only. All rights belong to the owner.</div>
    </div>
  )
}

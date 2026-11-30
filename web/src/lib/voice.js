// One realtime voice link per device: mic -> 16 kHz PCM16 up, 24 kHz PCM16 down, plus camera frames.
import { wsUrl } from './useCase.js'

const WORKLET = `
class Down extends AudioWorkletProcessor {
  constructor(){ super(); this.buf=[]; this.ratio=sampleRate/16000; this.acc=0; }
  process(inputs){
    const ch = inputs[0][0]; if(!ch) return true;
    let sum=0;
    for(let i=0;i<ch.length;i++){ sum+=ch[i]*ch[i]; this.acc+=1; if(this.acc>=this.ratio){ this.acc-=this.ratio; this.buf.push(ch[i]); } }
    if(this.buf.length>=640){ const o=new Int16Array(this.buf.length); for(let i=0;i<this.buf.length;i++){ const s=Math.max(-1,Math.min(1,this.buf[i])); o[i]=s<0?s*0x8000:s*0x7fff; } this.port.postMessage({pcm:o.buffer, level:Math.sqrt(sum/ch.length)},[o.buffer]); this.buf=[]; }
    return true;
  }
}
registerProcessor('down16k', Down);`

export class VoiceLink {
  constructor({ role, hospitalId, ptt, onStatus, onHeard, onSaid, onLevel }) {
    Object.assign(this, { role, hospitalId, ptt, onStatus, onHeard, onSaid, onLevel })
    this.talking = false
    this.playing = []
    this.playHead = 0
    this.muted = false
  }

  async start() {
    this.onStatus?.('connecting')
    this.ctx = new AudioContext()
    this.outCtx = new AudioContext({ sampleRate: 24000 })
    const url = URL.createObjectURL(new Blob([WORKLET], { type: 'application/javascript' }))
    await this.ctx.audioWorklet.addModule(url)
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 } })
    const src = this.ctx.createMediaStreamSource(this.stream)
    this.node = new AudioWorkletNode(this.ctx, 'down16k')
    src.connect(this.node)
    this.ws = new WebSocket(wsUrl('/ws/voice'))
    this.ws.binaryType = 'arraybuffer'
    this.ws.onopen = () => this.ws.send(JSON.stringify({ type: 'hello', role: this.role, lang: navigator.language, hospital_id: this.hospitalId, ptt: !!this.ptt }))
    this.ws.onmessage = (e) => {
      if (typeof e.data !== 'string') return this.play(e.data)
      const m = JSON.parse(e.data)
      if (m.type === 'status') this.onStatus?.(m.state, m)
      if (m.type === 'heard') this.onHeard?.(m.text)
      if (m.type === 'said') this.onSaid?.(m.text)
      if (m.type === 'interrupted') this.flush()
    }
    this.ws.onclose = () => this.onStatus?.('closed')
    this.node.port.onmessage = (e) => {
      const live = !this.muted && (!this.ptt || this.talking)
      this.onLevel?.('in', live ? e.data.level : 0)
      // push-to-talk: while not held, send silence so other devices' speakers can't trigger this one
      if (this.ws.readyState === 1) this.ws.send(live ? e.data.pcm : new ArrayBuffer(e.data.pcm.byteLength))
    }
  }

  play(buf) {
    const pcm = new Int16Array(buf)
    const f = new Float32Array(pcm.length)
    let sum = 0
    for (let i = 0; i < pcm.length; i++) { f[i] = pcm[i] / 32768; sum += f[i] * f[i] }
    const b = this.outCtx.createBuffer(1, f.length, 24000)
    b.copyToChannel(f, 0)
    const s = this.outCtx.createBufferSource()
    s.buffer = b
    s.connect(this.outCtx.destination)
    const t = Math.max(this.outCtx.currentTime + 0.02, this.playHead)
    s.start(t)
    this.playHead = t + b.duration
    this.playing.push(s)
    s.onended = () => { this.playing = this.playing.filter(x => x !== s) }
    this.onLevel?.('out', Math.sqrt(sum / f.length))
  }

  talk(on) {
    if (!this.ptt || on === this.talking) return
    this.talking = on
    if (on) this.flush()
    if (this.ws?.readyState === 1) this.ws.send(JSON.stringify({ type: 'ptt', on }))
  }

  flush() { this.playing.forEach(s => { try { s.stop() } catch {} }); this.playing = []; this.playHead = 0 }
  speaking() { return this.outCtx && this.playHead > this.outCtx.currentTime }
  sendFrame(b64) { if (this.ws?.readyState === 1) this.ws.send(JSON.stringify({ type: 'frame', data: b64 })) }
  stop() {
    try { this.ws?.close() } catch {}
    this.stream?.getTracks().forEach(t => t.stop())
    this.ctx?.close(); this.outCtx?.close()
  }
}

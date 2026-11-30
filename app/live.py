"""Bridge between a browser device and one Gemini Live session (audio in/out, camera frames, tools)."""
import asyncio
import base64
import json
import time
from typing import Dict, Optional

from fastapi import WebSocket, WebSocketDisconnect

from . import config
from . import services as S
from .agents import handle, instructions_for, tools_for
from .case import HUB, say

SESSIONS: Dict[str, "DeviceSession"] = {}


def voice_agent(role: str) -> str:
    """Which voice agent is talking on this device right now."""
    if role == "crew":
        return "assistant"
    if role == "caller":
        return "family" if HUB.case["phase"] in ("en_route", "handover") else "call"
    return ""


class DeviceSession:
    def __init__(self, ws: WebSocket, role: str, hospital_id: Optional[str], hospital_name: str, ptt: bool = False):
        self.ptt = ptt  # push-to-talk: the device marks speech start/end instead of automatic voice detection
        self.ws = ws
        self.role = role
        self.hospital_id = hospital_id
        self.hospital_name = hospital_name
        self.live = None
        self._send_lock = asyncio.Lock()
        self.user_line = None
        self.agent_line = None
        self.pending_note = None
        self.resume_handle = None  # lets the server reconnect to Live without losing the conversation

    async def inject(self, text: str):
        """Send a [System ...] message into the conversation so the agent acts on it."""
        if not self.live:
            return
        # the same system message twice in a short window (e.g. on accept and on reconnect) would make the agent repeat itself
        recent = getattr(self, "_recent_injects", {})
        t = time.time()
        if t - recent.get(text, 0) < 15:
            return
        recent[text] = t
        self._recent_injects = {k: v for k, v in recent.items() if t - v < 60}
        HUB.event("inject", text[:160], role=self.role)
        try:
            await self.live.send_client_content(turns={"role": "user", "parts": [{"text": text}]}, turn_complete=True)
        except Exception as e:
            HUB.event("error", f"inject failed: {e}", role=self.role)

    async def end(self, state: str):
        """Close this device's session from the server side (e.g. demo reset)."""
        try:
            await self.to_browser({"type": "status", "state": state})
            await self.ws.close()
        except Exception:
            pass

    async def to_browser(self, obj=None, audio: bytes = None):
        async with self._send_lock:
            if audio is not None:
                await self.ws.send_bytes(audio)
            else:
                await self.ws.send_json(obj)

    def live_config(self):
        from google.genai import types
        return types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            system_instruction=instructions_for(self.role, self.hospital_name),
            tools=[{"function_declarations": tools_for(self.role)}],
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            context_window_compression=types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow()),
            session_resumption=types.SessionResumptionConfig(handle=self.resume_handle),
            realtime_input_config=types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(disabled=True)) if self.ptt else None,
        )

    async def run(self):
        """Keep one Live session per device. Live connections have a limited lifetime, so when one ends
        the server reconnects with the resumption handle; the browser link stays open throughout."""
        client = S.genai_client("live")
        up = asyncio.ensure_future(self.uplink())
        first, retries = True, 0
        try:
            while True:
                async with client.aio.live.connect(model=config.LIVE_MODEL, config=self.live_config()) as live:
                    self.live = live
                    HUB.agent(voice_agent(self.role), "listening")
                    if first:
                        await self.to_browser({"type": "status", "state": "live", "model": config.LIVE_MODEL})
                        await self.on_connect()
                        first = False
                    else:
                        HUB.event("voice", "live session resumed", role=self.role)
                    down = asyncio.ensure_future(self.downlink())
                    done, _ = await asyncio.wait([up, down], return_when=asyncio.FIRST_COMPLETED)
                    if up in done:
                        down.cancel()
                        if up.exception() and not isinstance(up.exception(), WebSocketDisconnect):
                            raise up.exception()
                        return
                    err = down.exception()
                    self.live = None
                    if err and not self.resume_handle:
                        raise err
                retries += 1
                if retries > 30:
                    raise RuntimeError("live session kept closing")
                await asyncio.sleep(0.3)
        finally:
            up.cancel()
            HUB.agent(voice_agent(self.role), "idle")

    async def on_connect(self):
        c = HUB.case
        if self.role == "crew" and c["phase"] != "call":
            await self.inject(f"[System: case briefing] {json.dumps(_brief(), ensure_ascii=False)}")
        if self.role == "crew" and c["finder"].get("accepted") and not c["coach"].get("camera_on") and c["phase"] in ("on_scene", "en_route"):
            await asyncio.sleep(3)
            await self.inject(S.CAMERA_ASK)
        if self.role == "caller" and c["phase"] == "call" and (c.get("gps") or c.get("gps_outside")) and not c.get("gps_told"):
            from .main import gps_note
            c["gps_told"] = True
            await self.inject(gps_note())
        if self.role == "caller" and c["phase"] in ("en_route", "handover"):
            from .agents import FAMILY
            await self.inject(FAMILY)

    async def uplink(self):
        from google.genai import types
        while True:
            msg = await self.ws.receive()
            if msg.get("type") == "websocket.disconnect":
                raise WebSocketDisconnect()
            if not self.live:
                continue  # reconnecting; drop this chunk
            try:
                if msg.get("bytes"):
                    await self.live.send_realtime_input(audio=types.Blob(data=msg["bytes"], mime_type="audio/pcm;rate=16000"))
                elif msg.get("text"):
                    m = json.loads(msg["text"])
                    if m.get("type") == "ptt" and self.ptt:
                        if m.get("on"):
                            await self.live.send_realtime_input(activity_start=types.ActivityStart())
                        else:
                            await self.live.send_realtime_input(activity_end=types.ActivityEnd())
                    elif m.get("type") == "frame" and self.role == "crew" and HUB.case["coach"].get("camera_on"):
                        jpg = base64.b64decode(m["data"])
                        S.LAST_FRAME.update(data=jpg, t=time.time())
                        await self.live.send_realtime_input(video=types.Blob(data=jpg, mime_type="image/jpeg"))
                        HUB.case["coach"]["frames"] += 1
                        HUB.changed()
                    elif m.get("type") == "text":
                        S.on_user_text(self.role, m["text"])
                        await self.inject(m["text"])
            except Exception as e:
                if self.live and time.time() - getattr(self, "_last_up_err", 0) > 5:
                    self._last_up_err = time.time()
                    HUB.event("error", f"uplink: {str(e)[:120]}", role=self.role)

    async def downlink(self):
        from google.genai import types
        while True:
            got = False
            async for msg in self.live.receive():
                got = True
                if msg.session_resumption_update and msg.session_resumption_update.resumable and msg.session_resumption_update.new_handle:
                    self.resume_handle = msg.session_resumption_update.new_handle
                if msg.go_away:
                    HUB.event("voice", f"live session renewing (time left {msg.go_away.time_left})", role=self.role)
                if msg.tool_call:
                    responses = []
                    for f in msg.tool_call.function_calls:
                        try:
                            res = await handle(self.role, f.name, dict(f.args or {}), self)
                        except Exception as e:
                            res = {"error": str(e)}
                        HUB.event("tool", f"{f.name}({json.dumps(dict(f.args or {}), ensure_ascii=False)[:200]})", role=self.role)
                        responses.append(types.FunctionResponse(id=f.id, name=f.name, response={"result": res}))
                    await self.live.send_tool_response(function_responses=responses)
                sc = msg.server_content
                if not sc:
                    continue
                if sc.interrupted:
                    await self.to_browser({"type": "interrupted"})
                if sc.input_transcription and sc.input_transcription.text:
                    self.user_line = say(self.role, sc.input_transcription.text, final=False,
                                         finished=bool(sc.input_transcription.finished))
                    await self.to_browser({"type": "heard", "text": self.user_line["text"]})
                if sc.output_transcription and sc.output_transcription.text:
                    HUB.agent(voice_agent(self.role), "speaking")
                    self.agent_line = say(self.role + "_agent", sc.output_transcription.text, final=False,
                                          finished=bool(sc.output_transcription.finished))
                    await self.to_browser({"type": "said", "text": self.agent_line["text"]})
                if sc.model_turn:
                    for p in sc.model_turn.parts:
                        if p.inline_data and p.inline_data.data:
                            await self.to_browser(audio=p.inline_data.data)
                if sc.turn_complete or sc.generation_complete:
                    await self.close_lines()
                    HUB.agent(voice_agent(self.role), "listening")
            if not got:
                return  # the Live connection closed; run() reconnects

    async def close_lines(self):
        for attr in ("user_line", "agent_line"):
            line = getattr(self, attr)
            if line and not line["final"]:
                line["final"] = True
                if line["role"] in ("caller", "crew"):
                    S.on_user_text(line["role"], line["text"])
                if line["role"] == "caller" and HUB.case["phase"] in ("call", "dispatched", "on_scene"):
                    HUB.handoff("call", "relay", "caller's words → crew language")
                    asyncio.ensure_future(S.translate_line(line, ["crew"]))
                if line["role"] == "crew_agent" and self.pending_note and ("as per" in line["text"].lower() or len(line["text"]) > 80):
                    n, self.pending_note = self.pending_note, None
                    from .case import now
                    HUB.case["coach"]["notes"].append(dict(n, t=now(), text=line["text"].strip()))
                HUB.changed()
            setattr(self, attr, None)


def _brief():
    c = HUB.case
    u = c.get("unit") or {}
    return {"case": c["id"], "phase": c["phase"], "location": (c["pin"] or {}).get("label"),
            "triage": {k: v["value"] for k, v in c["triage"].items()},
            "eta_min": round((u.get("eta_s") or 0) / 60, 1)}


async def voice_ws(ws: WebSocket):
    await ws.accept()
    hello = json.loads(await ws.receive_text())
    role = hello.get("role")
    if role not in ("caller", "crew", "hospital"):
        await ws.close()
        return
    if hello.get("lang"):
        HUB.case["device_languages"][role] = hello["lang"]
    if not config.key_set():
        await ws.send_json({"type": "status", "state": "key_not_set"})
        await ws.close()
        return
    hid = hello.get("hospital_id")
    hname = ""
    if role == "hospital" and hid:
        try:
            hs = (await S.src_get("/hospitals"))["hospitals"]
            hname = next((h["name"] for h in hs if h["id"] == hid), "")
        except Exception:
            pass
    sess = DeviceSession(ws, role, hid, hname, ptt=bool(hello.get("ptt")))
    old = SESSIONS.get(role)
    SESSIONS[role] = sess
    if role == "hospital" and hid:
        S.HUMAN_DESKS[hid] = sess
    try:
        await sess.run()
    except WebSocketDisconnect:
        pass
    except Exception as e:
        HUB.event("error", f"{role} live session: {e}", role=role)
        try:
            await ws.send_json({"type": "status", "state": "error", "detail": str(e)[:300]})
        except Exception:
            pass
    finally:
        if SESSIONS.get(role) is sess:
            SESSIONS.pop(role, None)
        if hid and S.HUMAN_DESKS.get(hid) is sess:
            S.HUMAN_DESKS.pop(hid, None)

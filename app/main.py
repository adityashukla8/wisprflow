"""ResQOS app: three screens (caller, crew, hospital) over one shared case."""
import asyncio
import json
import time
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config
from . import services as S
from .agents import FAMILY
from .case import HUB, now
from .live import SESSIONS, voice_ws

app = FastAPI(title="ResQOS")
COACH_EVERY_S = 10
COACH_ALERT_GAP_S = 40


async def on_phase(old: str, new: str):
    c = HUB.case
    crew, caller = SESSIONS.get("crew"), SESSIONS.get("caller")
    if new == "dispatched":
        u = c["unit"]
        if caller:
            await caller.inject(f"[System] Ambulance {u['id']} is assigned and on the way. Routed ETA {round(u['eta_s'] / 60)} minutes. Tell the caller, then keep helping.")
        if crew:
            await crew.inject("[System: case briefing] " + json.dumps({"location": c["pin"]["label"], "triage": {k: v["value"] for k, v in c["triage"].items()}}, ensure_ascii=False))
    elif new == "on_scene":
        S.TASKS.append(asyncio.ensure_future(S.run_finder()))
        if crew:
            await crew.inject("[System] You have reached the patient. The hospital finder is checking hospitals now; you will get its updates.")
        if caller:
            await caller.inject("[System] The ambulance has reached the patient. Tell the caller the crew is with them.")
    elif old == "finder" and new == "accepted":
        acc = c["finder"]["accepted"]
        if caller:
            await caller.inject(f"[System: hospital update] {acc['name']} is ready to receive the patient. Tell them briefly and calmly.")
    elif new == "en_route":
        c["coach"]["active"] = True
        HUB.changed()
        if caller:
            await caller.inject(FAMILY)
    elif new == "handover":
        c["coach"]["active"] = False
        if crew:
            await crew.inject("[System] Arrived at the hospital. Tell the crew briefly.")
        if caller:
            await caller.inject("[System: hospital update] The ambulance has arrived at the hospital. Tell them calmly.")


async def coach_loop():
    """Vision watcher. Every few seconds it looks at the newest camera frame (shown on the tablet as 'Sees: ...').
    At fixed moments after the crew shares the camera (config), the assistant speaks unprompted: what it sees, then guidance.
    The timing is fixed; what it says comes from the live frame and the protocol library."""
    while True:
        await asyncio.sleep(3)
        c = HUB.case
        co = c["coach"]
        if not (co.get("camera_on") and c["phase"] in ("on_scene", "en_route") and co.get("active", True)):
            continue
        elapsed = now() - (co.get("camera_started") or now())
        spoken = co.setdefault("moments_done", [])
        due = next((m for m in config.VISION_MOMENTS_S if m not in spoken and elapsed >= m), None)
        if due is None and now() - co.get("last_look_t", 0) < COACH_EVERY_S:
            continue
        co["last_look_t"] = now()
        last = {}
        for v in c["vitals"]:
            last[v["name"].lower()] = v
        facts = {"triage": {k: v["value"] for k, v in c["triage"].items()},
                 "readings": {k: {"value": v["value"], "minutes_ago": round((now() - v["t"]) / 60, 1)} for k, v in last.items()},
                 "already_said": [n["text"] for n in co["notes"] if n.get("kind") == "vision_guidance"][-2:]}
        try:
            look = await S.coach_look(facts)
        except Exception as e:
            HUB.event("error", f"vision look: {e}")
            continue
        if not look.get("saw"):
            continue  # no fresh frame yet; a due moment waits for one
        co["last_look"] = {"t": now(), "saw": look["saw"]}
        HUB.agent("vision", "watching", look["saw"][:80])
        HUB.changed()
        crew = SESSIONS.get("crew")
        if due is None or not crew:
            continue
        spoken.append(due)
        concern = (look.get("concern") or "").strip()
        query = look.get("protocol_query") or concern or ((c["triage"].get("complaint") or {}).get("value", "") + " monitoring")
        refs = await S.protocols(query, "crew")
        co["pending_concern"] = concern or look["saw"]
        HUB.handoff("vision", "assistant", (concern or look["saw"])[:90])
        await crew.inject(
            "[System: vision observation] The camera shows: " + look["saw"] + ". Possible concern: " + (concern or "none noted")
            + ". Protocol entries: " + json.dumps([{"id": p["id"], "text": p["text"], "source": p["source"]} for p in refs[:2]], ensure_ascii=False)
            + ". Speak to the crew now, unprompted, in their language. First say what you can see, starting like 'From what I can see' "
              "(in Hinglish for example 'Main dekh sakta hoon ki'), in one sentence. Then one sentence of guidance starting 'As per <source>', "
              "using only the protocol text; if no entry fits, say what you will keep watching. Then call show_note with category "
              "vision_guidance, the text, what you saw and the protocol id.")


@app.on_event("startup")
async def startup():
    S.load_world()
    HUB.listeners.append(on_phase)
    asyncio.ensure_future(HUB.pump())
    asyncio.ensure_future(S.track_loop())
    asyncio.ensure_future(coach_loop())


_CREDIT = {}


async def clip_credit():
    """Title and channel of the configured clip, from YouTube's public oEmbed endpoint (cached)."""
    vid = config.CAM_YOUTUBE_ID
    if not vid:
        return None
    if vid not in _CREDIT:
        url = f"https://www.youtube.com/watch?v={vid}"
        credit = {"url": url, "title": None, "author": None, "author_url": None}
        try:
            import httpx
            async with httpx.AsyncClient(timeout=5) as cl:
                r = await cl.get("https://www.youtube.com/oembed", params={"url": url, "format": "json"})
                if r.status_code == 200:
                    j = r.json()
                    credit.update(title=j.get("title"), author=j.get("author_name"), author_url=j.get("author_url"))
                    _CREDIT[vid] = credit
        except Exception:
            pass
        return _CREDIT.get(vid, credit)
    return _CREDIT[vid]


@app.get("/api/config")
async def get_config():
    try:
        scale = (await S.src_get("/health"))["time_scale"]
    except Exception:
        scale = None
    return {"key_set": config.key_set(), "mode": "key set" if config.key_set() else "keyless", "backend": config.backend(), "live_model": config.LIVE_MODEL,
            "camera": {"youtube_id": config.CAM_YOUTUBE_ID, "start": config.CAM_START, "end": config.CAM_END,
                       "credit": await clip_credit()},
            "sim_time_scale": scale, "coverage": S.coverage()}


@app.post("/api/case/reset")
async def reset():
    """Start a new case. If the current one has already been used, do a full demo reset."""
    c = HUB.case
    if c["phase"] != "call" or c["pin"] or c["transcript"] or c["landmarks"]:
        return await demo_reset()
    HUB.reset()
    return {"ok": True, "case": HUB.case["id"]}


@app.post("/api/demo/reset")
async def demo_reset():
    """Full reset: new case, ambulances back at base, background work stopped, voice sessions closed
    (so no agent remembers the previous case). Devices return to their start screen."""
    for t in S.TASKS:
        t.cancel()
    S.TASKS.clear()
    for fut in S.DESK_REPLIES.values():
        if not fut.done():
            fut.cancel()
    S.DESK_REPLIES.clear()
    S.LAST_FRAME.clear()
    try:
        await S.src_post("/reset", {})
    except Exception as e:
        HUB.event("error", f"sources reset: {e}")
    for sess in list(SESSIONS.values()):
        await sess.end("reset")
    HUB.reset()
    return {"ok": True, "case": HUB.case["id"]}


class Gps(BaseModel):
    lat: float
    lon: float
    accuracy: Optional[float] = None


@app.post("/api/case/gps")
async def gps(g: Gps):
    if not S.in_coverage(g.lat, g.lon):
        HUB.case["gps_outside"] = g.dict()
        HUB.event("gps", "GPS fix is outside the mapped district; location from speech only", role="caller")
        await tell_caller_gps()
        return {"ok": True, "used": False, "km_away": round(_km_to_coverage(g.lat, g.lon))}
    HUB.case["gps"] = g.dict()
    HUB.event("gps", f"GPS fix ±{round(g.accuracy or 0)} m", role="caller")
    await tell_caller_gps()
    return {"ok": True, "used": True}


async def tell_caller_gps():
    """Let the call agent know what the phone's GPS gave, once, whichever arrives first (GPS or session)."""
    c = HUB.case
    sess = SESSIONS.get("caller")
    if not sess or not sess.live or c.get("gps_told") or c["phase"] != "call":
        return
    c["gps_told"] = True
    await sess.inject(gps_note())


def gps_note() -> str:
    from .locate import nearest_place
    c = HUB.case
    g = c.get("gps")
    if g:
        return (f"[System] Phone GPS: rough fix ±{round(g.get('accuracy') or 0)} m near {nearest_place((g['lat'], g['lon']), S.POIS)}. "
                "It is not exact; still get a nearby landmark to pin the spot.")
    return "[System] Phone GPS is not usable for this call (outside the mapped district or not shared). Locate from landmarks only."


def _km_to_coverage(lat: float, lon: float) -> float:
    from .geo import haversine_m
    b = S.coverage()
    return haversine_m((lat, lon), (min(max(lat, b["south"]), b["north"]), min(max(lon, b["west"]), b["east"]))) / 1000


@app.get("/api/hospitals")
async def hospitals():
    return await S.src_get("/hospitals")


@app.get("/api/fleet")
async def fleet():
    return await S.src_get("/fleet")


class DeskDecision(BaseModel):
    accept: bool
    bay: Optional[str] = None
    reason: Optional[str] = None


@app.post("/api/camera/on")
async def camera_on():
    """Button fallback for the crew's voice consent to camera analysis."""
    c = HUB.case
    c["coach"]["camera_on"] = True
    c["coach"]["active"] = True
    c["coach"]["camera_started"] = now()
    HUB.agent("vision", "watching", "camera shared by the crew")
    HUB.handoff("assistant", "vision", "crew allowed camera analysis")
    HUB.event("camera", "crew allowed the assistant to watch the patient camera (button)", role="crew")
    return {"ok": True}


@app.post("/api/desk/{hid}/respond")
async def desk_respond(hid: str, d: DeskDecision):
    fut = S.DESK_REPLIES.get(hid)
    if not fut or fut.done():
        return JSONResponse({"ok": False, "why": "no open request"}, 409)
    fut.set_result({"accept": d.accept, "bay": d.bay, "reason": d.reason or ("accepted" if d.accept else "refused")})
    return {"ok": True}


@app.post("/api/desk/{hid}/claim")
async def desk_claim(hid: str):
    """A staffed laptop says it is this hospital's ER desk, even without a voice session."""
    S.HUMAN_DESKS.setdefault(hid, None)
    return {"ok": True}


@app.websocket("/ws/case")
async def case_ws(ws: WebSocket):
    await ws.accept()
    HUB.subs.add(ws)
    await ws.send_json({"type": "case", "case": HUB.case})
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        HUB.subs.discard(ws)


@app.websocket("/ws/voice")
async def voice(ws: WebSocket):
    await voice_ws(ws)


if config.WEB_DIST.exists():
    app.mount("/assets", StaticFiles(directory=config.WEB_DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    async def spa(path: str):
        f = config.WEB_DIST / path
        if path and f.is_file():
            return FileResponse(f)
        return FileResponse(config.WEB_DIST / "index.html")

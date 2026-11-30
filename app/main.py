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
COACH_EVERY_S = 20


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
        asyncio.ensure_future(S.run_finder())
        if crew:
            await crew.inject("[System] You have reached the patient. Scribe mode: log readings as the crew calls them out. The hospital finder has started.")
        if caller:
            await caller.inject("[System] The ambulance has reached the patient. Tell the caller the crew is with them.")
    elif old == "finder" and new == "accepted":
        acc = c["finder"]["accepted"]
        if crew:
            await crew.inject(f"[System] {acc['name']} accepted the patient ({acc.get('bay') or 'bay not named'}). Road ETA from scene {acc['eta_min']} min. Tell the crew in one sentence.")
    elif new == "en_route":
        c["coach"]["active"] = True
        c["coach"]["camera_started"] = now()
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
    while True:
        await asyncio.sleep(COACH_EVERY_S)
        c = HUB.case
        crew = SESSIONS.get("crew")
        if not (crew and c["coach"]["active"] and c["phase"] == "en_route"):
            continue
        last = {}
        for v in c["vitals"]:
            last[v["name"].lower()] = v
        facts = {k: {"value": v["value"], "minutes_ago": round((now() - v["t"]) / 60, 1)} for k, v in last.items()}
        await crew.inject("[System: coach check] Latest recorded readings with age in minutes: "
                          + json.dumps(facts, ensure_ascii=False)
                          + ". Look at the latest camera frames too.")


@app.on_event("startup")
async def startup():
    S.load_world()
    HUB.listeners.append(on_phase)
    asyncio.ensure_future(HUB.pump())
    asyncio.ensure_future(S.track_loop())
    asyncio.ensure_future(coach_loop())


@app.get("/api/config")
async def get_config():
    try:
        scale = (await S.src_get("/health"))["time_scale"]
    except Exception:
        scale = None
    return {"key_set": config.key_set(), "mode": "key set" if config.key_set() else "keyless", "live_model": config.LIVE_MODEL,
            "camera": {"youtube_id": config.CAM_YOUTUBE_ID, "start": config.CAM_START, "end": config.CAM_END},
            "sim_time_scale": scale, "coverage": S.coverage()}


@app.post("/api/case/reset")
async def reset():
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

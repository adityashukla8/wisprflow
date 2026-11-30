"""Services the agents call: sources client, dispatch, tracking, hospital finder, translation, needs."""
import asyncio
import json
from typing import Any, Dict, List, Optional

import httpx

from . import config
from .case import HUB, now
from .geo import Roads, haversine_m, load_pois

ROADS: Optional[Roads] = None
POIS: List[Dict] = []


def load_world():
    global ROADS, POIS
    ROADS = Roads()
    POIS = load_pois()


def coverage() -> Dict:
    lats = [p[0] for p in ROADS.nodes.values()]
    lons = [p[1] for p in ROADS.nodes.values()]
    return {"south": min(lats), "north": max(lats), "west": min(lons), "east": max(lons)}


def in_coverage(lat: float, lon: float) -> bool:
    b = coverage()
    return b["south"] <= lat <= b["north"] and b["west"] <= lon <= b["east"]


_clients: Dict[str, Any] = {}


def genai_client(kind: str = "text"):
    """kind 'live' or 'text'. Vertex AI uses a regional endpoint for Live and the global one for text."""
    if not config.key_set():
        return None
    if kind not in _clients:
        from google import genai
        if config.use_vertex():
            loc = config.LIVE_LOCATION if kind == "live" else config.TEXT_LOCATION
            _clients[kind] = genai.Client(vertexai=True, project=config.GCP_PROJECT, location=loc)
        else:
            _clients[kind] = genai.Client(api_key=config.GEMINI_API_KEY)
    return _clients[kind]


async def llm_json(prompt: Any, fallback: Any) -> Any:
    """prompt: a string, or a list of parts (strings and image parts)."""
    c = genai_client()
    if not c:
        return fallback
    last = None
    for model in config.TEXT_MODELS:
        for attempt in range(2):
            try:
                r = await c.aio.models.generate_content(
                    model=model, contents=prompt, config={"response_mime_type": "application/json"})
                return json.loads(r.text)
            except Exception as e:
                last = e
                await asyncio.sleep(0.6 * (attempt + 1))
    HUB.event("error", f"text model: {str(last)[:160]}")
    return fallback


async def src_get(path: str, **params) -> Dict:
    async with httpx.AsyncClient(base_url=config.SOURCES_URL, timeout=20) as c:
        r = await c.get(path, params=params)
        r.raise_for_status()
        return r.json()


async def src_post(path: str, body: Dict) -> Dict:
    async with httpx.AsyncClient(base_url=config.SOURCES_URL, timeout=30) as c:
        r = await c.post(path, json=body)
        r.raise_for_status()
        return r.json()


# ---------------- translation ----------------
async def translate(text: str, target: Optional[str]) -> Optional[str]:
    if not target or not text.strip():
        return None
    out = await llm_json(
        "Translate this emergency-call utterance for the listener. Keep numbers, drug names and place names. "
        f"Target language (as the listener speaks it, code-mixing allowed): {target}. "
        'Return JSON {"text": "..."}. Utterance: ' + text, {"text": None})
    return out.get("text")


def listener_lang(role: str) -> Optional[str]:
    c = HUB.case
    return c["languages"].get(role) or c["device_languages"].get(role)


async def translate_line(line: Dict, targets: List[str]):
    HUB.agent("relay", "working", "translating for " + ", ".join(targets))
    for t in targets:
        lang = listener_lang(t)
        if not lang:
            continue
        tx = await translate(line["text"], lang)
        if tx:
            line["translations"][t] = tx
            HUB.changed()
    HUB.agent("relay", "idle", "last: " + (line["text"][:40] if line.get("text") else ""))


# ---------------- dispatch and tracking ----------------
async def dispatch():
    c = HUB.case
    if c["unit"] or not c["pin"]:
        return
    HUB.handoff("call", "dispatch", f"pin set near {c['pin']['label']}")
    HUB.agent("dispatch", "working", "routing free ambulances to the pin")
    fleet = (await src_get("/fleet"))["units"]
    scene = (c["pin"]["lat"], c["pin"]["lon"])
    options = []
    for u in fleet:
        if u["status"] != "free":
            continue
        r = await asyncio.to_thread(ROADS.route, (u["lat"], u["lon"]), scene)
        options.append((r["seconds"], u, r))
    if not options:
        HUB.event("dispatch", "no free ambulance in the fleet feed")
        return
    options.sort(key=lambda x: x[0])
    secs, u, r = options[0]
    await src_post(f"/fleet/{u['id']}/trip", {"coords": r["coords"], "cum_secs": r["cum_secs"],
                                               "label": f"to scene {c['id']}"})
    c["unit"] = {"id": u["id"], "type": u["type"], "base": u["base"], "eta_s": secs, "route": r["coords"],
                 "leg": "to_scene", "lat": u["lat"], "lon": u["lon"], "assigned_at": now(),
                 "considered": [{"id": x[1]["id"], "eta_min": round(x[0] / 60, 1)} for x in options]}
    HUB.event("dispatch", f"{u['id']} assigned, routed ETA {round(secs / 60)} min", eta_min=round(secs / 60))
    HUB.agent("dispatch", "watching", f"{u['id']} assigned · tracking ETA")
    HUB.handoff("dispatch", "call", f"{u['id']} assigned, ETA {round(secs / 60)} min")
    HUB.set_phase("dispatched")


async def track_loop():
    while True:
        await asyncio.sleep(1.0)
        c = HUB.case
        u = c.get("unit")
        if not u:
            continue
        try:
            fleet = (await src_get("/fleet"))
        except Exception:
            continue
        me = next((x for x in fleet["units"] if x["id"] == u["id"]), None)
        if not me:
            continue
        u["lat"], u["lon"], u["eta_s"] = me["lat"], me["lon"], me["remaining_s"]
        u["time_scale"] = fleet["time_scale"]
        if me["arrived"] and u["leg"] == "to_scene" and c["phase"] == "dispatched":
            HUB.event("arrival", f"{u['id']} reached the patient")
            HUB.handoff("dispatch", "finder", "ambulance on scene · find a hospital")
            HUB.agent("dispatch", "done", f"{u['id']} on scene")
            HUB.set_phase("on_scene")
        elif me["arrived"] and u["leg"] == "to_hospital" and c["phase"] == "en_route":
            HUB.event("arrival", f"{u['id']} reached {c['finder']['accepted']['name']}")
            HUB.set_phase("handover")
        HUB.changed()


async def start_transport() -> Dict:
    c = HUB.case
    acc = c["finder"].get("accepted")
    if not acc:
        return {"ok": False, "why": "no hospital has accepted yet", "finder": c["finder"]["state"]}
    u = c["unit"]
    r = await asyncio.to_thread(ROADS.route, (u["lat"], u["lon"]), (acc["lat"], acc["lon"]))
    await src_post(f"/fleet/{u['id']}/trip", {"coords": r["coords"], "cum_secs": r["cum_secs"],
                                               "label": f"to {acc['name']}", "time_scale": config.TRANSPORT_TIME_SCALE})
    u.update({"leg": "to_hospital", "route": r["coords"], "eta_s": r["seconds"]})
    if not c["coach"].get("camera_on"):
        c["coach"]["camera_asked"] = True
    HUB.event("transport", f"leaving for {acc['name']}, ETA {round(r['seconds'] / 60)} min")
    HUB.agent("dispatch", "watching", f"to {acc['name']} · tracking ETA")
    HUB.handoff("assistant", "family", "patient on the way · caller line becomes family companion")
    HUB.set_phase("en_route")
    return {"ok": True, "destination": acc["name"], "eta_min": round(r["seconds"] / 60),
            "next": "Tell the crew the destination and ETA in one sentence."
                    + ("" if HUB.case["coach"].get("camera_on") else " Then ask permission to watch the patient through the camera; if they agree, call start_camera.")}


# ---------------- needs and hospital finder ----------------
NEED_ENUM = ["trauma", "ct", "neurosurgery", "icu", "cath_lab", "obstetrics", "burns", "paediatric"]


async def derive_needs():
    c = HUB.case
    facts = {"triage": c["triage"], "vitals": [v for v in c["vitals"]], "transcript": [l["text"] for l in c["transcript"][-30:]]}
    out = await llm_json(
        "You are a 108 destination planner. From the case facts, list the hospital capabilities this patient needs "
        f"now, choosing only from {NEED_ENUM}. Be conservative: include only what the facts support. "
        'Return JSON {"needs": [...], "why": "one short sentence"}. Facts: ' + json.dumps(facts, ensure_ascii=False),
        {"needs": [], "why": "needs could not be derived (no model)"})
    needs = [n for n in out.get("needs", []) if n in NEED_ENUM]
    c["needs"] = {"list": needs, "why": out.get("why", "")}
    HUB.event("needs", f"needs: {', '.join(needs) or 'none stated'} ({out.get('why', '')})")
    return needs


TASKS: List[asyncio.Future] = []  # background work for the current case (cancelled on demo reset)
HUMAN_DESKS: Dict[str, Any] = {}  # hospital id -> live session of a staffed laptop
DESK_REPLIES: Dict[str, asyncio.Future] = {}
DESK_WAIT_S = 90


async def tell_crew(text: str):
    from .live import SESSIONS
    crew = SESSIONS.get("crew")
    if crew:
        await crew.inject("[System: hospital finder] " + text + " Tell the crew all of it in one or two short sentences, including any reason given.")


CAMERA_ASK = ("[System: camera request] Now, unprompted, ask the crew in their language for permission to observe the patient "
              "through the camera so you can guide them while they treat (for example 'Kya main camera se patient ko observe kar sakta hoon, "
              "taaki aap treat karte waqt main guide kar sakun?'). If they agree in any words, call start_camera.")


async def ask_camera():
    """The assistant asks for camera consent once a hospital is locked (or as soon as the crew's voice connects after that)."""
    from .live import SESSIONS
    c = HUB.case
    c["coach"]["camera_asked"] = True
    case_id = c["id"]
    await asyncio.sleep(6)  # let the acceptance sentence finish first
    for attempt in range(2):  # ask, and ask once more if the camera is still off
        crew = SESSIONS.get("crew")
        if HUB.case["id"] != case_id or c["coach"].get("camera_on"):
            return
        if crew:
            await crew.inject(CAMERA_ASK if attempt == 0 else
                              "[System: camera request] The camera is still not shared. Ask the crew once more, briefly, in their language, "
                              "whether you may observe the patient through the camera to guide them. If they agree, call start_camera.")
        await asyncio.sleep(25)


def _why(reason: Optional[str]) -> str:
    return (reason or "no reason given").replace("_", " ")


async def run_finder():
    c = HUB.case
    f = c["finder"]
    if f["state"] not in ("idle", "failed"):
        return
    f["state"] = "ranking"
    HUB.agent("finder", "working", "deriving needs and ranking hospitals")
    HUB.changed()
    needs = await derive_needs()
    hs = (await src_get("/hospitals"))["hospitals"]
    scene = (c["pin"]["lat"], c["pin"]["lon"])
    ranked = []
    for h in hs:
        r = await asyncio.to_thread(ROADS.route, scene, (h["lat"], h["lon"]))
        covers = [n for n in needs if n in h["listed"]]
        ranked.append({"id": h["id"], "name": h["name"], "lat": h["lat"], "lon": h["lon"], "listed": h["listed"],
                       "eta_min": round(r["seconds"] / 60, 1), "covers": covers,
                       "missing_listed": [n for n in needs if n not in h["listed"]]})
    # destination rule: hospitals listed for every need first, then nearest by road time
    ranked.sort(key=lambda h: (len(h["missing_listed"]), h["eta_min"]))
    f["ranking"] = ranked
    f["state"] = "calling"
    HUB.event("finder", "ranked " + ", ".join(f"{h['name']} ({h['eta_min']} min)" for h in ranked[:4]))
    summary = patient_summary()
    first = next((h for h in ranked if not h["missing_listed"]), None)
    if first:
        HUB.agent("finder", "working", f"checking {first['name']}")
        await tell_crew(f"The patient needs {', '.join(needs).replace('_', ' ') or 'emergency care'}. "
                        f"Checking availability at {first['name']}, {first['eta_min']} minutes away.")
    for i, h in enumerate(ranked):
        if h["missing_listed"]:
            f["calls"].append({"hospital": h["name"], "id": h["id"], "t": now(), "status": "skipped", "accept": False,
                               "reason": "not listed for " + ", ".join(h["missing_listed"])})
            continue
        call = {"hospital": h["name"], "id": h["id"], "t": now(), "via": None, "status": "sent", "accept": None, "reason": None}
        f["calls"].append(call)
        f["pending"] = h["id"]
        HUB.changed()
        if h["id"] in HUMAN_DESKS:
            call["via"] = "staffed ER desk"
            res = await ask_human_desk(h, needs, summary)
        else:
            call["via"] = "hospital system (simulated source)"
            try:
                res = await src_post(f"/hospitals/{h['id']}/desk", {"message": request_text(needs, summary),
                                                                   "needs": needs, "patient_summary": summary})
            except Exception as e:
                res = {"accept": False, "reason": f"line failed: {e}", "reply": None}
        call.update({"accept": res.get("accept"), "status": "accepted" if res.get("accept") else "rejected",
                     "reason": res.get("reason"), "bay": res.get("bay"), "t_done": now()})
        HUB.event("finder", f"{h['name']}: {'ACCEPTED' if res.get('accept') else 'refused'} - {res.get('reason')}",
                  accept=bool(res.get("accept")))
        if not res.get("accept"):
            nxt = next((x for x in ranked[i + 1:] if not x["missing_listed"]), None)
            HUB.handoff("finder", "assistant", f"{h['name']}: {_why(res.get('reason'))}")
            if nxt:
                HUB.agent("finder", "working", f"checking {nxt['name']}")
            await tell_crew(f"{h['name']} replied: {_why(res.get('reason'))}. "
                            + (f"Now checking {nxt['name']}, {nxt['eta_min']} minutes away." if nxt else "No other listed hospital left."))
        if res.get("accept"):
            HUB.agent("finder", "done", f"{h['name']} locked")
            HUB.handoff("finder", "assistant", f"{h['name']} accepted · destination locked")
            HUB.case["coach"]["camera_asked"] = True
            await tell_crew(f"{h['name']} has confirmed it can take the patient; locking it as the destination. "
                            f"Road time {h['eta_min']} minutes.")
            TASKS.append(asyncio.ensure_future(ask_camera()))
            f["accepted"] = dict(h, bay=res.get("bay"), reason=res.get("reason"))
            f["state"] = "accepted"
            f["pending"] = None
            HUB.changed()
            for fn in list(HUB.listeners):
                asyncio.ensure_future(fn("finder", "accepted"))
            return
    f["state"] = "failed"
    HUB.agent("finder", "done", "no hospital accepted")
    f["pending"] = None
    HUB.event("finder", "no hospital accepted; escalate to control room")


def request_text(needs: List[str], summary: str) -> str:
    return f"108 ambulance with a patient needing {', '.join(needs) or 'emergency care'}. {summary} Can you take them?"


def patient_summary() -> str:
    c = HUB.case
    t = "; ".join(f"{k}: {v.get('value')}" for k, v in c["triage"].items())
    v = "; ".join(f"{x['name']} {x['value']}" for x in c["vitals"])
    return f"Triage: {t}. Vitals: {v or 'not yet measured'}."


async def ask_human_desk(h: Dict, needs: List[str], summary: str) -> Dict:
    loop = asyncio.get_event_loop()
    fut = loop.create_future()
    DESK_REPLIES[h["id"]] = fut
    sess = HUMAN_DESKS.get(h["id"])
    if sess:
        await sess.inject(
            "[System: incoming 108 request] An ambulance is asking whether your hospital can take this patient. "
            f"Needs: {', '.join(needs) or 'not stated'}. {summary} Tell the desk staff briefly in their language, "
            "then listen. When they decide, call respond_to_request.")
    try:
        return await asyncio.wait_for(fut, DESK_WAIT_S)
    except asyncio.TimeoutError:
        return {"accept": False, "reason": "no answer from the desk", "reply": None}
    finally:
        DESK_REPLIES.pop(h["id"], None)


# ---------------- protocols ----------------
async def protocols(q: str, audience: str) -> List[Dict]:
    try:
        return (await src_get("/protocols/search", q=q, audience=audience))["results"]
    except Exception:
        return []


# ---------------- coach vision check ----------------
LAST_FRAME: Dict[str, Any] = {}  # {"data": jpeg bytes, "t": epoch}


async def coach_look(facts: Dict) -> Dict:
    """Look at the newest camera frame with the case facts; report whether the crew should be told something."""
    from google.genai import types
    f = LAST_FRAME
    if not f.get("data") or now() - f["t"] > 15:
        return {"needs_action": False, "saw": None}
    HUB.agent("vision", "working", "analysing the latest frame")
    prompt = ("You watch an ambulance patient camera for the crew. Describe briefly what you see of the patient and "
              "equipment. Decide if something needs the crew's attention now (for example: patient position, airway, "
              "bleeding, a monitor showing an alarming value, a reading that is old for this patient). Do not invent "
              "what is not visible. Return JSON {\"saw\": \"one short line\", \"needs_action\": true|false, "
              "\"concern\": \"one short line or empty\", \"protocol_query\": \"keywords to look up or empty\"}. "
              "Case facts: " + json.dumps(facts, ensure_ascii=False))
    return await llm_json([types.Part.from_bytes(data=f["data"], mime_type="image/jpeg"), prompt],
                          {"needs_action": False, "saw": None})


# ---------------- code-backed extraction from what people say ----------------
INTAKE_FIELDS = ["name", "age", "sex", "onset", "what_happened", "conscious", "breathing", "conditions", "medication", "allergies"]


async def extract_intake(text: str):
    """Pull patient facts from one caller utterance into the shared record, whether or not the voice agent called its tool."""
    c = HUB.case
    if c["phase"] not in ("call", "dispatched", "on_scene") or len(text.strip()) < 8:
        return
    out = await llm_json(
        "A caller on a 108 emergency line said the utterance below about the patient. Extract only facts they stated, for these "
        f"fields: {INTAKE_FIELDS}. Values: short plain English (for example age '62', sex 'male', onset '30 minutes ago', "
        "medication 'BP tablets, Ecosprin daily (taken today)', allergies 'none'). Omit fields not stated. Return a JSON object. "
        "Utterance: " + text, {})
    if not isinstance(out, dict):
        return
    got = []
    for k, v in out.items():
        if k in INTAKE_FIELDS and isinstance(v, (str, int, float)) and str(v).strip():
            if c["triage"].get(k, {}).get("value") != str(v):
                c["triage"][k] = {"value": str(v), "said": text[:200], "t": now(), "by": "intake extractor"}
                got.append(k)
    if got:
        HUB.event("triage", "intake: " + ", ".join(got), role="caller")
        HUB.agent("relay", "idle", "intake: " + ", ".join(got))


async def camera_consent(text: str):
    """After the assistant asks to watch the camera, decide from the crew's reply (any wording) whether they agreed."""
    c = HUB.case
    if not c["coach"].get("camera_asked") or c["coach"].get("camera_on"):
        return
    out = await llm_json(
        "An ambulance crew was just asked whether the AI assistant may watch the patient through the camera. "
        'Did this reply agree? Return JSON {"agree": true|false|null} (null if the reply is about something else). Reply: ' + text,
        {"agree": None})
    if out.get("agree") is True and not c["coach"].get("camera_on"):
        c["coach"].update(camera_on=True, active=True, camera_started=now())
        HUB.agent("vision", "watching", "camera shared by the crew")
        HUB.handoff("assistant", "vision", "crew allowed camera analysis")
        HUB.event("camera", "crew allowed the assistant to watch the patient camera", role="crew")


def on_user_text(role: str, text: str):
    """Called for every finished utterance from a person (speech transcript, or typed text in tests)."""
    if role == "caller":
        TASKS.append(asyncio.ensure_future(extract_intake(text)))
    elif role == "crew":
        TASKS.append(asyncio.ensure_future(camera_consent(text)))

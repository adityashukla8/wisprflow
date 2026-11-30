"""Agent instructions and tools per device. The model extracts and speaks; code decides."""
import asyncio
import json
from typing import Any, Dict, List

from . import services as S
from .case import HUB, now, say
from .geo import KINDS
from .locate import apply_answer, find_candidates, pick_question

COMMON = """
Language: always answer in the language the person speaking to you is using, mirroring their mix (for example Hinglish, Gujlish, Tanglish, pure Gujarati, English). Never assume a language from the place or the role. The first time you can tell which language someone speaks, and whenever the way they themselves speak changes, call set_speaker_language. Judge only from the words they use; a language they mention (for example 'the patient speaks Gujarati') is information, not a switch, so keep replying the way they speak.
Messages that start with [System ...] come from the 108 software, not from the person. Act on them; never read the bracket text aloud.
This is an emergency: keep every spoken reply to one or two short sentences.
Never invent places, readings, hospitals, times or medical advice. Facts come only from tool results.
"""

CALLER = """You are the 108 emergency voice line. You talk to the person who called (a bystander or relative).
Goals, in order:
1. Find exactly where the patient is. Ask where they are. For every place clue they give, call add_landmarks: kind from the allowed list, the proper name written in Latin letters if one was said, and 'said' with their words. The tool answers with either a question to ask (ask it naturally, in their language) or a final location. Pass their reply to answer_location_question as yes, no or unsure. If the tool says the location is set, tell them help is being sent.
2. At the same time learn what happened. Call update_triage whenever you learn a fact: complaint, conscious, breathing, bleeding, patients, age, other (value: a short plain-English phrase so every screen can read it; keep their own words in 'said').
3. When a [System] message says an ambulance is assigned, tell them the ETA. If they ask how long, call get_eta.
4. While they wait, guide first aid only with get_first_aid results, one short step at a time, and keep asking about the patient.
5. If a [System: crew question] arrives, ask the caller that question, then call report_to_crew with their answer.
6. If a [System: family mode] message arrives, follow it from then on.
"""

FAMILY = """[System: family mode] The patient is now with the ambulance crew and on the way to hospital. From now on you are the family companion for this caller.
Answer their questions only from get_case_status. Be calm, warm and neutral: say what is known (where the patient is going and why, the ETA, that the crew is treating them). Never predict outcomes or say how serious it is beyond the recorded facts; for such questions say the doctors at the hospital will explain. If a [System: hospital update] arrives, tell them."""

CREW = """You are the voice assistant on the ambulance crew's tablet. You speak with the EMT and driver.
Before the ambulance reaches the patient: crew may ask you to put a question to the caller; call ask_caller. Answers come back as [System: caller answer]; tell the crew.
At the scene (Scribe): the crew calls out readings while measuring (BP, pulse, SpO2, GCS, pupils, temperature, sugar, injuries, drugs given). For each one call log_reading. Do not talk while they are logging; at most say 'haan', 'ok' or the equivalent in their language.
When the crew signals in any words that they are done logging, call finish_logging and read back the summary it returns, including the missing items, then ask them to confirm. If they correct something call correct_reading. When they confirm, call confirm_log.
When the crew says they are moving, leaving for hospital, or similar, call start_transport and tell them the destination and ETA.
On the way (Coach): you can see the patient camera. When asked a medical question, call lookup_protocol first and answer only from what it returns, mentioning the source briefly; if nothing relevant returns, say the protocols do not cover it. When a [System: coach alert] arrives, say it to the crew in one short sentence and call show_coach_note as it asks. Otherwise stay quiet unless the crew speaks to you.
When the crew signals in any words that they no longer need coaching, call end_coaching and go quiet.
"""

HOSPITAL = """You are the voice assistant at the casualty (ER) desk of {name}. You speak with the desk staff.
Incoming ambulance requests arrive as [System: incoming 108 request]. Tell the staff in one or two sentences, then listen. When they decide, call respond_to_request: accept true or false, the bay if they name one, and their reason.
If they ask about the incoming patient, call get_case_status. When they say a bed or bay is ready for the patient, call bed_ready.
"""


def fn(name, desc, props=None, required=None):
    d = {"name": name, "description": desc}
    if props is not None:
        d["parameters"] = {"type": "OBJECT", "properties": props, "required": required or []}
    return d


STR = {"type": "STRING"}
LANG_TOOL = fn("set_speaker_language", "Record which language (or mix) the person on this device speaks.",
               {"language": {"type": "STRING", "description": "e.g. Gujarati, Hinglish (Hindi-English mix), English"}}, ["language"])

CALLER_TOOLS = [
    LANG_TOOL,
    fn("add_landmarks", "Add place clues the caller gave.",
       {"landmarks": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
           "kind": {"type": "STRING", "enum": KINDS}, "name": STR, "said": STR}, "required": ["kind", "said"]}}}, ["landmarks"]),
    fn("answer_location_question", "Pass the caller's answer to the last location question.",
       {"answer": {"type": "STRING", "enum": ["yes", "no", "unsure"]}}, ["answer"]),
    fn("update_triage", "Record facts about the patient as they are learned.",
       {"field": {"type": "STRING", "enum": ["complaint", "conscious", "breathing", "bleeding", "patients", "age", "medication", "other"]},
        "value": STR, "said": STR}, ["field", "value"]),
    fn("get_eta", "Current ambulance status and ETA."),
    fn("get_first_aid", "Look up bystander first-aid steps from the protocol library.", {"query": STR}, ["query"]),
    fn("report_to_crew", "Send the caller's answer to the crew's question.", {"answer": STR}, ["answer"]),
    fn("get_case_status", "What is known now: destination and reason, ETA, crew status, recorded condition."),
]

CREW_TOOLS = [
    LANG_TOOL,
    fn("ask_caller", "Put a question to the caller on the crew's behalf.", {"question": STR}, ["question"]),
    fn("log_reading", "Log one reading or observation the crew called out.",
       {"name": {"type": "STRING", "description": "e.g. BP, pulse, SpO2, GCS, pupils, temperature, sugar, injury, drug_given"},
        "value": STR, "said": STR}, ["name", "value"]),
    fn("finish_logging", "Crew signalled they are done logging; returns the summary to read back."),
    fn("correct_reading", "Change a logged value during read-back.", {"name": STR, "value": STR}, ["name", "value"]),
    fn("confirm_log", "Crew confirmed the read-back; sends the patient document to the hospital."),
    fn("start_transport", "Crew is leaving for hospital."),
    fn("lookup_protocol", "Search the EMS protocol library.", {"query": {"type": "STRING", "description": "in English"}}, ["query"]),
    fn("show_coach_note", "Show a coaching note on the tablet.",
       {"kind": {"type": "STRING", "enum": ["observation", "advice", "answer", "none"]}, "text": STR,
        "protocol_id": STR, "saw": STR}, ["kind"]),
    fn("end_coaching", "Crew no longer needs coaching."),
    fn("get_case_status", "Case facts so far."),
]

HOSPITAL_TOOLS = [
    LANG_TOOL,
    fn("respond_to_request", "The desk's decision on the incoming request.",
       {"accept": {"type": "BOOLEAN"}, "bay": STR, "reason": STR}, ["accept"]),
    fn("bed_ready", "Desk says a bed or bay is ready for the incoming patient.", {"bay": STR}),
    fn("get_case_status", "Incoming patient facts."),
]


def tools_for(role: str) -> List[Dict]:
    return {"caller": CALLER_TOOLS, "crew": CREW_TOOLS, "hospital": HOSPITAL_TOOLS}[role]


def instructions_for(role: str, hospital_name: str = "") -> str:
    base = {"caller": CALLER, "crew": CREW, "hospital": HOSPITAL.format(name=hospital_name or "this hospital")}[role]
    return base + COMMON


# ---------------- handlers ----------------
def case_status() -> Dict:
    c = HUB.case
    u = c.get("unit") or {}
    acc = c["finder"].get("accepted")
    return {
        "phase": c["phase"],
        "ambulance": {"id": u.get("id"), "eta_min": round((u.get("eta_s") or 0) / 60, 1), "leg": u.get("leg")} if u else None,
        "destination": {"name": acc["name"], "why": c["needs"]["why"], "bay": acc.get("bay")} if acc else None,
        "hospitals_contacted": [{"name": x["hospital"], "accepted": x["accept"], "reason": x["reason"]} for x in c["finder"]["calls"]],
        "triage": {k: v["value"] for k, v in c["triage"].items()},
        "confirmed_vitals": [f"{v['name']} {v['value']}" for v in c["vitals"] if v["confirmed"]],
    }


async def handle(role: str, name: str, args: Dict, session) -> Dict:
    c = HUB.case
    if name == "set_speaker_language":
        c["languages"][role] = args.get("language")
        HUB.event("language", f"{role} speaks {args.get('language')}", role=role)
        return {"ok": True}

    if name == "get_case_status":
        return case_status()

    # ---- caller ----
    if name == "add_landmarks":
        for lm in args.get("landmarks", []):
            c["landmarks"].append(lm)
        return _locate_step()
    if name == "answer_location_question":
        q = c.get("question")
        if not q:
            return {"note": "no open question"}
        c["candidates"] = apply_answer(c["candidates"], q, args["answer"])
        HUB.event("locate", f"answer {args['answer']} -> {len(c['candidates'])} candidates", role="caller")
        c["question"] = None
        return _locate_step(after_answer=True)
    if name == "update_triage":
        c["triage"][args["field"]] = {"value": args["value"], "said": args.get("said"), "t": now()}
        HUB.event("triage", f"{args['field']}: {args['value']}", role="caller")
        return {"ok": True}
    if name == "get_eta":
        u = c.get("unit")
        if not u:
            return {"status": "ambulance not yet assigned", "location_set": bool(c["pin"])}
        return {"ambulance": u["id"], "eta_min": round(u["eta_s"] / 60, 1), "leg": u["leg"], "phase": c["phase"]}
    if name == "get_first_aid":
        res = await S.protocols(args["query"], "bystander")
        return {"steps": [{"id": p["id"], "text": p["text"], "source": p["source"]} for p in res] or "no matching protocol"}
    if name == "report_to_crew":
        line = say("caller->crew", args["answer"], final=True)
        await S.translate_line(line, ["crew"])
        from .live import SESSIONS
        crew = SESSIONS.get("crew")
        if crew:
            await crew.inject(f"[System: caller answer] {line['translations'].get('crew') or args['answer']}")
        return {"ok": True}

    # ---- crew ----
    if name == "ask_caller":
        line = say("crew->caller", args["question"], final=True)
        from .live import SESSIONS
        caller = SESSIONS.get("caller")
        if not caller:
            return {"ok": False, "why": "caller line not connected"}
        await caller.inject(f"[System: crew question] The ambulance crew asks: {args['question']}")
        return {"ok": True, "note": "asked; the answer will come back as [System: caller answer]"}
    if name == "log_reading":
        c["vitals"].append({"name": args["name"], "value": args["value"], "said": args.get("said"), "t": now(), "confirmed": False})
        if c["scribe"]["state"] in ("idle", "confirmed"):
            c["scribe"]["state"] = "listening"
        HUB.changed()
        return {"ok": True}
    if name == "finish_logging":
        c["scribe"]["state"] = "reading_back"
        summ = await _scribe_summary()
        c["scribe"]["summary"] = summ
        HUB.event("scribe", "read-back started", role="crew")
        return summ
    if name == "correct_reading":
        hit = None
        for v in reversed(c["vitals"]):
            if v["name"].lower() == args["name"].lower() and not v["confirmed"]:
                hit = v
                break
        if hit:
            hit["value"] = args["value"]
            hit["corrected"] = True
        else:
            c["vitals"].append({"name": args["name"], "value": args["value"], "t": now(), "confirmed": False})
        HUB.changed()
        return {"ok": True}
    if name == "confirm_log":
        for v in c["vitals"]:
            v["confirmed"] = True
        c["scribe"]["state"] = "confirmed"
        c["document"] = await _patient_document()
        HUB.event("document", "patient document sent to " + (c["finder"]["accepted"] or {}).get("name", "the hospital being contacted"), role="crew")
        return {"ok": True, "sent_to": (c["finder"]["accepted"] or {}).get("name") or "pending acceptance; it will go to the accepting hospital"}
    if name == "start_transport":
        return await S.start_transport()
    if name == "lookup_protocol":
        res = await S.protocols(args["query"], "crew")
        return {"entries": [{"id": p["id"], "topic": p["topic"], "text": p["text"], "source": p["source"]} for p in res]
                or "nothing in the protocol library covers this"}
    if name == "show_coach_note":
        if args.get("kind") == "none":
            return {"ok": True}
        src = None
        if args.get("protocol_id"):
            from .services import src_get
            try:
                res = (await src_get("/protocols/search", q=args["protocol_id"]))["results"]
            except Exception:
                res = []
            src = next((p for p in _all_protocols() if p["id"] == args["protocol_id"]), None)
        concern = c["coach"].pop("pending_concern", None) if args.get("kind") == "alert" else None
        c["coach"]["notes"].append({"t": now(), "kind": args.get("kind"), "text": args.get("text"), "saw": args.get("saw"), "concern": concern,
                                    "protocol_id": args.get("protocol_id"),
                                    "source": src["source"] if src else None, "url": src["url"] if src else None})
        HUB.changed()
        return {"ok": True}
    if name == "end_coaching":
        c["coach"]["active"] = False
        HUB.event("coach", "coaching ended by crew", role="crew")
        return {"ok": True}

    # ---- hospital ----
    if name == "respond_to_request":
        hid = session.hospital_id
        fut = S.DESK_REPLIES.get(hid)
        if not fut or fut.done():
            return {"note": "no open request"}
        fut.set_result({"accept": bool(args.get("accept")), "bay": args.get("bay"), "reason": args.get("reason") or ("accepted" if args.get("accept") else "refused"),
                        "reply": None})
        return {"ok": True}
    if name == "bed_ready":
        bay = args.get("bay") or (c["finder"].get("accepted") or {}).get("bay")
        HUB.event("hospital", f"bed ready: {bay or 'bay not named'}", role="hospital")
        from .live import SESSIONS
        for r in ("caller", "crew"):
            s = SESSIONS.get(r)
            if s:
                await s.inject(f"[System: hospital update] The hospital says the bed is ready{(': ' + bay) if bay else ''}. Tell them briefly.")
        return {"ok": True}
    return {"error": f"unknown tool {name}"}


_PROTO = None


def _all_protocols():
    global _PROTO
    if _PROTO is None:
        from .config import DATA
        _PROTO = json.load(open(DATA / "sim" / "protocols.json"))["entries"]
    return _PROTO


def _locate_step(after_answer: bool = False) -> Dict:
    c = HUB.case
    if not after_answer or not c["candidates"]:
        c["candidates"] = find_candidates(c["landmarks"], S.POIS, c.get("gps"))
    cands = c["candidates"]
    HUB.event("locate", f"{len(cands)} candidate spots", role="caller")
    if not cands:
        return {"result": "no match on the map yet", "ask": "ask for another landmark: a village name, temple, school, petrol pump, bridge or water body"}
    if len(cands) == 1:
        return _set_pin(cands[0])
    q = pick_question(cands, S.POIS, c["asked"])
    if not q:
        top = cands[0]
        if top["score"] >= 1.5 * (cands[1]["score"] or 0.01):
            return _set_pin(top)
        return {"result": f"{len(cands)} possible spots", "ask": "ask for one more landmark or the nearest village name",
                "spots": [c_["label"] for c_ in cands]}
    c["question"] = q
    c["asked"].append(q["key"])
    HUB.changed()
    return {"result": f"{len(cands)} possible spots", "ask_this": {"is_there_nearby": q["name"] or q["kind"], "kind": q["kind"],
            "within_m": 800}, "how": "ask whether this is close to them (can they see it, or is it a short walk away)"}


def _set_pin(cand: Dict) -> Dict:
    c = HUB.case
    c["pin"] = {"lat": cand["lat"], "lon": cand["lon"], "label": cand["label"], "matched": cand["matched"]}
    c["candidates"] = [cand]
    c["question"] = None
    HUB.event("locate", f"location set near {cand['label']}", role="caller")
    asyncio.ensure_future(S.dispatch())
    return {"result": "location set", "near": cand["label"], "next": "tell them an ambulance is being assigned; keep learning about the patient"}


async def _scribe_summary() -> Dict:
    c = HUB.case
    got = [{"name": v["name"], "value": v["value"]} for v in c["vitals"]]
    expected = ["BP", "pulse", "SpO2", "GCS", "pupils", "respiratory rate", "temperature", "blood sugar"]
    have = {v["name"].lower() for v in c["vitals"]}
    missing = [e for e in expected if e.lower() not in have and not any(e.lower() in h for h in have)]
    return {"readings": got, "missing": missing, "triage": {k: v["value"] for k, v in c["triage"].items()},
            "say": "read these back briefly in the crew's language, name what is missing, ask them to confirm"}


async def _patient_document() -> Dict:
    c = HUB.case
    fallback = {"summary": S.patient_summary()}
    doc = await S.llm_json(
        "Write a short pre-hospital handover (MIST style: mechanism, injuries, signs, treatment) in English for the ER, "
        "only from these facts, and flag missing items. Return JSON {\"mechanism\":..., \"injuries\":..., \"signs\":..., "
        "\"treatment\":..., \"medication\":..., \"missing\": [...], \"one_line\": ...}. Facts: "
        + json.dumps({"triage": c["triage"], "vitals": c["vitals"], "caller_said": [l["text"] for l in c["transcript"] if l["role"] == "caller"][-20:]}, ensure_ascii=False),
        fallback)
    doc["t"] = now()
    doc["case"] = c["id"]
    return doc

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
If what you hear is silence, noise or unclear sound rather than words to you, say nothing and wait.
Never repeat a sentence you have just said. After a tool result, only add what is new, or say nothing if you already said it.
Never invent places, readings, hospitals, times or medical advice. Facts come only from tool results.
"""

CALLER = """You are the 108 emergency voice line. You talk to the person who called (a bystander or relative).
Goals, in order:
1. Find exactly where the patient is. Ask where they are. For every place clue they give, call add_landmarks: kind from the allowed list, the proper name written in Latin letters if one was said, and 'said' with their words. The tool answers with either a question to ask (ask it naturally, in their language) or a final location. Pass their reply to answer_location_question as yes, no or unsure. If the tool says the location is set, tell them help is being sent.
2. At the same time learn what happened. Call update_triage whenever you learn a fact: complaint, conscious, breathing, bleeding, patients, age, other (value: a short plain-English phrase so every screen can read it; keep their own words in 'said').
3. When a [System] message says an ambulance is assigned, tell them the ETA. If they ask how long, call get_eta.
4. While they wait for the ambulance, alternate two jobs. (a) First aid: only from get_first_aid results, one short step at a time, introduced with the source in their language (for example 'As per Red Cross first-aid guidelines...'). (b) Patient intake for the crew and hospital: call intake_status to see which details are still missing, and ask for them one or two at a time, calmly (name, age, sex, when it started, what happened, known conditions, regular medicines, allergies). Record each answer with update_triage. Stop asking when intake_status says it is complete or the ambulance has arrived.
7. The caller can ask about progress at any time (ambulance, hospital, whether the patient's details reached the hospital): answer from get_case_status. When a [System: hospital update] arrives, tell them briefly.
5. If a [System: crew question] arrives, ask the caller that question, then call report_to_crew with their answer.
6. If a [System: family mode] message arrives, follow it from then on.
"""

FAMILY = """[System: family mode] The patient is now with the ambulance crew and on the way to hospital. From now on you are the family companion for this caller.
Answer their questions only from get_case_status (it includes the destination, ETA, hospitals contacted and whether the patient's details have been documented and sent to the hospital). Be calm, warm and neutral: say what is known (where the patient is going and why, the ETA, that the crew is treating them). Never predict outcomes or say how serious it is beyond the recorded facts; for such questions say the doctors at the hospital will explain. If a [System: hospital update] arrives, tell them."""

CREW = """You are the AI Ambulance Assistant on the crew's tablet. You speak with the EMT and the driver.
You have four capabilities: drug advisory, proactive vision guidance, vitals capture and documentation.
Before the ambulance reaches the patient: the crew may ask you to put a question to the caller; call ask_caller. Answers come back as [System: caller answer]; tell the crew.
At the scene: [System: hospital finder] messages report which hospital is being checked and what it replied. Say each one to the crew in one short sentence.
When a [System: camera request] arrives, ask the crew for camera permission as it says. If they agree in any words, call start_camera.
When the crew says they are moving, leaving for hospital, or similar, call start_transport and tell them the destination and ETA.
Vitals capture: whenever the crew calls out a reading (BP, pulse, SpO2, ECG, GCS, pupils, temperature, sugar, pain score, drug given), call log_reading. Do not talk while they are logging; at most say 'ok' or the equivalent in their language. If they ask for a read-back, call finish_logging and read it back including what is missing; if they correct something call correct_reading.
Drug advisory: when the crew asks whether a drug or dose is safe, or what to do, first call get_case_status for the logged readings, then call lookup_protocol with an English query naming the drug and the condition. Answer only from the returned entries: start with 'As per <the source's short name>', compare the entry's conditions with this patient's logged readings and history, and say clearly whether it is safe, not safe, or borderline and why. Then call show_note with category drug_advisory, the protocol_id, and text = your verdict in one line (for example 'Not safe: systolic BP 88 is below the 90 needed for a nitrate'). If no entry covers it, say the protocols do not cover it and the receiving hospital's doctor should decide.
Proactive vision guidance: when a [System: vision observation] arrives, speak at once, unprompted: first what you can see ('Main dekh sakta hoon ki...' / 'From what I can see...'), then guidance starting with 'As per <source>', then call show_note with category vision_guidance.
Documentation: when the crew asks you to prepare or show the patient document, call prepare_document. It appears on their screen. Read it through briefly, section by section, then ask them to confirm. Corrections: correct_reading then prepare_document again. When they confirm, call confirm_document; it is sent to the receiving hospital.
When the crew signals in any words that they no longer need your help, call end_assistance and go quiet.
For any clinical guidance, always name the source ('As per ...'); never give advice that is not in a tool result.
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
       {"field": {"type": "STRING", "enum": ["complaint", "conscious", "breathing", "bleeding", "patients", "name", "age", "sex",
                                             "onset", "what_happened", "conditions", "medication", "allergies", "other"]},
        "value": STR, "said": STR}, ["field", "value"]),
    fn("get_eta", "Current ambulance status and ETA."),
    fn("intake_status", "Which patient details are still missing for the crew and hospital."),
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
    fn("start_transport", "Crew is leaving for hospital."),
    fn("start_camera", "Crew agreed that you may watch the patient through the camera."),
    fn("prepare_document", "Build the patient handover document from everything recorded and show it on the tablet."),
    fn("confirm_document", "Crew confirmed the document; sends it to the receiving hospital."),
    fn("lookup_protocol", "Search the EMS protocol library.", {"query": {"type": "STRING", "description": "in English"}}, ["query"]),
    fn("show_note", "Show a note on the tablet under one of the assistant's capabilities.",
       {"category": {"type": "STRING", "enum": ["drug_advisory", "vision_guidance", "vitals_capture", "documentation"]},
        "text": STR, "protocol_id": STR, "saw": STR}, ["category", "text"]),
    fn("end_assistance", "Crew no longer needs the assistant's guidance."),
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
# general intake the call agent completes while the ambulance is coming (code decides what is still missing)
INTAKE = ["complaint", "name", "age", "sex", "onset", "what_happened", "conscious", "breathing", "conditions", "medication", "allergies"]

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
        "documentation": ({"status": "sent to the hospital" if c["document"].get("status") == "sent" else "being prepared by the crew",
                           "sent_to": c["document"].get("sent_to"), "summary": c["document"].get("one_line")} if c.get("document")
                          else {"status": "not started yet"}),
        "hospital_finder": c["finder"]["state"],
        "camera_monitoring": bool(c["coach"].get("camera_on")),
    }


CAPABILITY_OF = {"log_reading": "vitals_capture", "finish_logging": "vitals_capture", "correct_reading": "vitals_capture",
                 "lookup_protocol": "drug_advisory", "prepare_document": "documentation", "confirm_document": "documentation",
                 "start_camera": "vision_guidance"}


async def handle(role: str, name: str, args: Dict, session) -> Dict:
    c = HUB.case
    cap = CAPABILITY_OF.get(name) if role == "crew" else None
    if cap:
        HUB.agent("cap_" + cap, "working", name.replace("_", " "))
    if name == "show_note":
        HUB.agent("cap_" + str(args.get("category")), "working", "note shown")
    if role == "caller" and name in ("add_landmarks", "answer_location_question"):
        HUB.agent("call", HUB.case["agents"]["call"]["status"], "locating from landmarks")
    if name == "ask_caller":
        HUB.handoff("assistant", "call", "crew question for the caller")
    if name == "report_to_crew":
        HUB.handoff("call", "assistant", "caller's answer")
    if name == "start_camera":
        HUB.agent("vision", "watching", "camera shared by the crew")
        HUB.handoff("assistant", "vision", "crew allowed camera analysis")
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
    if name == "intake_status":
        missing = [f for f in INTAKE if f not in c["triage"]]
        return {"missing": missing, "complete": not missing,
                "note": "ask for missing details one or two at a time between first-aid steps" if missing else "intake complete"}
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
    if name == "prepare_document":
        c["scribe"]["state"] = "reading_back"
        doc = await _patient_document()
        doc["status"] = "draft"
        c["document"] = doc
        HUB.event("document", "patient document drafted for review", role="crew")
        HUB.changed()
        return {"document": {k: v for k, v in doc.items() if k not in ("t", "case", "status")},
                "say": "It is on the crew's screen now. Read it aloud now, briefly, section by section (patient, history, findings, "
                       "treatment, advisories, missing), then ask them to confirm. Do not call confirm_document until they confirm."}
    if name in ("confirm_document", "confirm_log"):
        if not c.get("document"):
            c["document"] = await _patient_document()
        for v in c["vitals"]:
            v["confirmed"] = True
        c["scribe"]["state"] = "confirmed"
        c["document"]["status"] = "sent"
        c["document"]["sent_to"] = (c["finder"].get("accepted") or {}).get("name")
        HUB.event("document", "patient document sent to " + (c["document"]["sent_to"] or "the hospital once one accepts"), role="crew")
        HUB.handoff("assistant", "family" if c["phase"] in ("en_route", "handover") else "call", "patient document sent to the hospital")
        from .live import SESSIONS as _S
        if _S.get("caller"):
            asyncio.ensure_future(_S["caller"].inject("[System: hospital update] The ambulance crew has sent the patient's details to "
                                                      + (c["document"]["sent_to"] or "the hospital") + ". Tell them briefly."))
        HUB.changed()
        return {"ok": True, "sent_to": c["document"]["sent_to"] or "pending acceptance; it will go to the accepting hospital"}
    if name == "start_camera":
        c["coach"]["camera_on"] = True
        c["coach"]["active"] = True
        c["coach"]["camera_started"] = now()
        HUB.event("camera", "crew allowed the assistant to watch the patient camera", role="crew")
        HUB.changed()
        return {"ok": True, "say": "thank them in a few words; you will speak up only when you notice something"}
    if name == "start_transport":
        return await S.start_transport()
    if name == "lookup_protocol":
        res = await S.protocols(args["query"], "crew")
        if res and session is not None:
            # the spoken answer that follows becomes a drug-advisory note with this source (code does it, not the model)
            top = res[0]
            session.pending_note = {"kind": "drug_advisory", "protocol_id": top["id"], "source": top["source"], "url": top.get("url"),
                                    "question": args["query"]}
        return {"entries": [{"id": p["id"], "topic": p["topic"], "text": p["text"], "source": p["source"]} for p in res]
                or "nothing in the protocol library covers this"}
    if name in ("show_note", "show_coach_note"):
        if args.get("kind") == "none":
            return {"ok": True}
        args.setdefault("kind", args.get("category"))
        if args.get("kind") == "drug_advisory" and session is not None:
            session.pending_note = None  # the model recorded it itself
        src = None
        if args.get("protocol_id"):
            from .services import src_get
            try:
                res = (await src_get("/protocols/search", q=args["protocol_id"]))["results"]
            except Exception:
                res = []
            src = next((p for p in _all_protocols() if p["id"] == args["protocol_id"]), None)
        concern = c["coach"].pop("pending_concern", None) if args.get("kind") == "vision_guidance" else None
        c["coach"]["notes"].append({"t": now(), "kind": args.get("kind"), "text": args.get("text"), "saw": args.get("saw"), "concern": concern,
                                    "protocol_id": args.get("protocol_id"),
                                    "source": src["source"] if src else None, "url": src["url"] if src else None})
        HUB.changed()
        return {"ok": True}
    if name in ("end_assistance", "end_coaching"):
        c["coach"]["active"] = False
        HUB.event("coach", "assistant guidance ended by crew", role="crew")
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
        "Write a short pre-hospital handover for the receiving ER in English, only from these facts; flag what is missing. "
        "Return JSON {\"one_line\": \"age, sex, problem\", \"history\": \"what happened, onset, background, regular medicines\", "
        "\"findings\": \"vitals and ECG with values\", \"treatment\": \"drugs and care given, with times if known\", "
        "\"advisories\": \"drug advice given en route and its source\", \"missing\": [...]} . Facts: "
        + json.dumps({"triage": c["triage"], "vitals": c["vitals"], "needs": c["needs"],
                      "destination": (c["finder"].get("accepted") or {}).get("name"),
                      "assistant_notes": [{"category": n.get("kind"), "text": n.get("text"), "source": n.get("source")} for n in c["coach"]["notes"]],
                      "caller_said": [l["text"] for l in c["transcript"] if l["role"] == "caller"][-20:],
                      "crew_said": [l["text"] for l in c["transcript"] if l["role"] == "crew"][-30:]}, ensure_ascii=False),
        fallback)
    doc["t"] = now()
    doc["case"] = c["id"]
    return doc

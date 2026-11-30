"""The one shared case record and its live fan-out to the three screens."""
import asyncio
import time
import uuid
from typing import Any, Dict, List, Optional, Set

from fastapi import WebSocket

PHASES = ["call", "dispatched", "on_scene", "en_route", "handover", "closed"]


def now() -> float:
    return time.time()


def new_case() -> Dict[str, Any]:
    return {
        "id": "108-" + uuid.uuid4().hex[:4].upper(),
        "created": now(),
        "phase": "call",
        "languages": {"caller": None, "crew": None, "hospital": None},
        "device_languages": {},
        "gps": None,
        "landmarks": [],
        "candidates": [],
        "question": None,
        "asked": [],
        "pin": None,
        "triage": {},
        "needs": {"list": [], "why": ""},
        "unit": None,
        "transcript": [],
        "vitals": [],
        "scribe": {"state": "idle", "summary": None},
        "document": None,
        "finder": {"state": "idle", "ranking": [], "calls": [], "accepted": None, "pending": None},
        "coach": {"active": False, "notes": [], "frames": 0, "camera_started": None},
        "family": {"messages": []},
        "events": [],
        # orchestration view: which agent is doing what, and the handoffs between them
        "agents": {a: {"status": "idle", "detail": "", "t": 0} for a in AGENTS},
        "handoffs": [],
    }


# voice agents talk to people; background agents work on the case and report through the voice agents
AGENTS = ["call", "dispatch", "relay", "finder", "assistant", "vision", "family",
          "cap_vitals_capture", "cap_drug_advisory", "cap_vision_guidance", "cap_documentation"]


class Hub:
    """Holds the current case and pushes every change to subscribed screens."""

    def __init__(self):
        self.case: Dict[str, Any] = new_case()
        self.subs: Set[WebSocket] = set()
        self._dirty = asyncio.Event()
        self.listeners: List = []  # callables(case, event) for phase changes

    def event(self, kind: str, text: str, role: str = "system", **extra):
        e = {"t": now(), "kind": kind, "role": role, "text": text}
        e.update(extra)
        self.case["events"].append(e)
        self.changed()
        return e

    def changed(self):
        self._dirty.set()

    def agent(self, aid: str, status: str, detail: Optional[str] = None):
        """Update one agent's status (idle, listening, speaking, working, watching, done)."""
        a = self.case["agents"].get(aid)
        if a is None:
            return
        if a["status"] == status and (detail is None or a["detail"] == detail):
            return
        a["status"] = status
        if detail is not None:
            a["detail"] = detail
        a["t"] = now()
        self.changed()

    def handoff(self, frm: str, to: str, text: str):
        """Record work passed from one agent to another."""
        self.case["handoffs"].append({"t": now(), "from": frm, "to": to, "text": text})
        del self.case["handoffs"][:-30]
        self.changed()

    def set_phase(self, phase: str):
        if self.case["phase"] == phase:
            return
        old = self.case["phase"]
        self.case["phase"] = phase
        self.event("phase", f"{old} -> {phase}", phase=phase)
        for fn in list(self.listeners):
            asyncio.ensure_future(fn(old, phase))

    def reset(self):
        self.case = new_case()
        self.changed()

    async def pump(self):
        while True:
            await self._dirty.wait()
            self._dirty.clear()
            msg = {"type": "case", "case": self.case}
            dead = []
            for ws in list(self.subs):
                try:
                    await ws.send_json(msg)
                except Exception:
                    dead.append(ws)
            for ws in dead:
                self.subs.discard(ws)
            await asyncio.sleep(0.15)


HUB = Hub()


def say(role: str, text: str, lang: Optional[str] = None, final: bool = True, finished: bool = False) -> Dict:
    """Append (or extend) a transcript line for a speaker.
    Live transcription streams pieces and may also send the whole utterance again at the end (finished=True);
    a piece that repeats what is already there replaces the line instead of doubling it."""
    tr = HUB.case["transcript"]
    if tr and tr[-1]["role"] == role and not tr[-1]["final"]:
        line = tr[-1]
        have, new = line["text"].strip(), text.strip()
        if new and (finished or len(new) > 12) and (new == have or new.startswith(have) or have.endswith(new)):
            line["text"] = text if len(new) >= len(have) else line["text"]
        else:
            line["text"] += text
        line["final"] = final
    else:
        line = {"id": uuid.uuid4().hex[:8], "t": now(), "role": role, "text": text, "lang": lang,
                "final": final, "translations": {}}
        tr.append(line)
    HUB.changed()
    return line

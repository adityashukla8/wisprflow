"""SIMULATED SOURCES service: stands in for the 108 fleet GPS feed, the state hospital directory,
hospital ER desks and the protocol library. The app talks to it over HTTP like it would to real systems."""
import json
import os
import time
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

DATA = Path(os.environ.get("RESQOS_DATA", Path(__file__).resolve().parent.parent / "data")) / "sim"
TEXT_MODEL = os.environ.get("RESQOS_TEXT_MODEL", "gemini-3.8-flash")
TIME_SCALE = float(os.environ.get("RESQOS_SIM_TIME_SCALE", "4"))
DESK_RESPONSE_S = float(os.environ.get("RESQOS_SIM_DESK_RESPONSE_S", "5"))

app = FastAPI(title="ResQOS simulated sources")
HOSPITALS = {h["id"]: h for h in json.load(open(DATA / "hospitals.json"))["hospitals"]}
FLEET = {u["id"]: dict(u) for u in json.load(open(DATA / "fleet.json"))["units"]}
PROTOCOLS = json.load(open(DATA / "protocols.json"))["entries"]
TRIPS: Dict[str, Dict] = {}


@app.post("/reset")
def reset():
    """Demo reset: every unit back at base and free, no trips in progress."""
    TRIPS.clear()
    FLEET.clear()
    FLEET.update({u["id"]: dict(u) for u in json.load(open(DATA / "fleet.json"))["units"]})
    return {"ok": True, "units": len(FLEET)}


@app.get("/health")
def health():
    return {"ok": True, "time_scale": TIME_SCALE}


# ---------- fleet ----------
def _position(u: Dict) -> Dict:
    trip = TRIPS.get(u["id"])
    if not trip:
        return {"lat": u["lat"], "lon": u["lon"], "remaining_s": 0, "arrived": False}
    elapsed = (time.time() - trip["t0"]) * (trip.get("time_scale") or TIME_SCALE)
    secs, coords = trip["cum_secs"], trip["coords"]
    if elapsed >= secs[-1]:
        lat, lon = coords[-1]
        return {"lat": lat, "lon": lon, "remaining_s": 0, "arrived": True}
    i = max(k for k in range(len(secs)) if secs[k] <= elapsed)
    j = min(i + 1, len(secs) - 1)
    span = (secs[j] - secs[i]) or 1
    f = (elapsed - secs[i]) / span
    lat = coords[i][0] + (coords[j][0] - coords[i][0]) * f
    lon = coords[i][1] + (coords[j][1] - coords[i][1]) * f
    return {"lat": lat, "lon": lon, "remaining_s": secs[-1] - elapsed, "arrived": False}


@app.get("/fleet")
def fleet():
    return {"time_scale": TIME_SCALE, "units": [dict(u, **_position(u), trip=TRIPS.get(u["id"], {}).get("label")) for u in FLEET.values()]}


class Trip(BaseModel):
    coords: List[List[float]]
    cum_secs: List[float]
    label: str
    status: str = "busy"
    time_scale: Optional[float] = None


@app.post("/fleet/{uid}/trip")
def start_trip(uid: str, trip: Trip):
    if uid not in FLEET:
        raise HTTPException(404, "no such unit")
    u = FLEET[uid]
    pos = _position(u)
    u["lat"], u["lon"] = pos["lat"], pos["lon"]
    TRIPS[uid] = {"coords": trip.coords, "cum_secs": trip.cum_secs, "t0": time.time(), "label": trip.label,
                  "time_scale": trip.time_scale}
    u["status"] = trip.status
    return {"ok": True}


# ---------- hospital directory ----------
@app.get("/hospitals")
def hospitals():
    """The directory: what each hospital is listed as offering. Live state is only known by asking the desk."""
    return {"hospitals": [{k: h[k] for k in ("id", "name", "lat", "lon", "level", "listed")} for h in HOSPITALS.values()]}


class DeskCall(BaseModel):
    message: str
    needs: List[str] = []
    patient_summary: str = ""


def _desk_rule(h: Dict, needs: List[str]) -> Dict:
    live = h["live"]
    missing = [n for n in needs if not live.get(n)]
    if live.get("er_beds_free", 0) <= 0:
        return {"accept": False, "reason": "no ER bed free", "missing": missing}
    if missing:
        return {"accept": False, "reason": "not available now: " + ", ".join(missing), "missing": missing}
    return {"accept": True, "reason": "can take the patient", "missing": []}


@app.post("/hospitals/{hid}/desk")
async def desk(hid: str, call: DeskCall):
    """A simulated hospital answering a transfer request from its own live state."""
    h = HOSPITALS.get(hid)
    if not h:
        raise HTTPException(404, "no such hospital")
    import asyncio
    await asyncio.sleep(float(h.get("desk_response_s", DESK_RESPONSE_S)))  # a real desk takes a moment to check
    decision = _desk_rule(h, call.needs)
    if decision["accept"]:
        decision["bay"] = "ER bay %d" % (h["live"].get("er_beds_free", 1))
    return dict(decision, hospital=h["name"])


# ---------- protocol library ----------
@app.get("/protocols/search")
def protocols(q: str, audience: Optional[str] = None, k: int = 3):
    words = [w for w in q.lower().replace(",", " ").split() if len(w) > 2]
    scored = []
    for p in PROTOCOLS:
        if audience and audience not in p["for"]:
            continue
        hay = (p["topic"] + " " + " ".join(p["keywords"]) + " " + p["text"]).lower()
        s = sum(2 if any(w in kw for kw in p["keywords"]) else (1 if w in hay else 0) for w in words)
        if s:
            scored.append((s, p))
    scored.sort(key=lambda x: -x[0])
    return {"results": [p for _, p in scored[:k]]}

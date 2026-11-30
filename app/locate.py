"""Plain-code location finding: spoken landmarks -> candidate spots -> one narrowing question.

The model only turns speech into {kind, name} landmarks and yes/no answers.
Which spots are candidates, and which question splits them, is decided here from the map data.
"""
import difflib
from typing import Dict, List, Optional

from .config import CLUSTER_RADIUS_M, MAX_CANDIDATES
from .geo import haversine_m

NEAR_M = 800  # "close by" for narrowing questions


def _norm(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum() or ch == " ").strip()


def name_score(spoken: str, names: List[str]) -> float:
    sp = _norm(spoken)
    if not sp:
        return 0.0
    best = 0.0
    for n in names:
        nn = _norm(n)
        if not nn:
            continue
        if sp in nn or nn in sp:
            best = max(best, 0.95)
        best = max(best, difflib.SequenceMatcher(None, sp, nn).ratio())
    return best


def _matches(lm: Dict, pois: List[Dict]) -> List[Dict]:
    """POIs that could be this landmark, with a weight. Named matches weigh more than kind-only."""
    out = []
    kind, name = lm.get("kind"), (lm.get("name") or "").strip()
    for p in pois:
        w = 0.0
        if name:
            s = name_score(name, p["names"])
            if s >= 0.75:
                w = 2.0 * s
        if kind and p["kind"] == kind:
            w = max(w, 1.0) if not name else (w + 0.5 if w else 0.6)
        if w > 0:
            out.append({"poi": p, "w": w})
    return out


def find_candidates(landmarks: List[Dict], pois: List[Dict], gps: Optional[Dict] = None,
                    excluded: Optional[List[str]] = None) -> List[Dict]:
    excluded = set(excluded or [])
    if not landmarks and not gps:
        return []
    per_lm = [(lm, _matches(lm, pois)) for lm in landmarks]
    per_lm = [x for x in per_lm if x[1]]
    anchors: Dict[str, Dict] = {}
    if per_lm:
        # anchor on the most specific landmark: fewest matches
        per_lm.sort(key=lambda x: len(x[1]))
        for m in per_lm[0][1]:
            anchors[m["poi"]["id"]] = m["poi"]
    elif gps:
        anchors["gps"] = {"id": "gps", "lat": gps["lat"], "lon": gps["lon"], "name": "GPS fix", "kind": "gps"}
    cands = []
    for a in anchors.values():
        if a["id"] in excluded:
            continue
        pt = (a["lat"], a["lon"])
        score, matched = 0.0, []
        for lm, ms in per_lm:
            best, bm = 0.0, None
            for m in ms:
                d = haversine_m(pt, (m["poi"]["lat"], m["poi"]["lon"]))
                if d <= CLUSTER_RADIUS_M:
                    v = m["w"] * (1 - 0.5 * d / CLUSTER_RADIUS_M)
                    if v > best:
                        best, bm = v, m["poi"]
            if bm:
                score += best
                matched.append({"said": lm.get("said") or lm.get("name") or lm.get("kind"),
                                "poi": bm["name"] or bm["kind"], "kind": bm["kind"]})
        if gps:
            d = haversine_m(pt, (gps["lat"], gps["lon"]))
            limit = max(3 * float(gps.get("accuracy") or 1000), 3000)
            if d > limit:
                continue
            score += 1.0 * (1 - d / limit)
        cands.append({"id": a["id"], "lat": a["lat"], "lon": a["lon"], "score": round(score, 3),
                      "matched": matched, "label": nearest_place(pt, pois)})
    cands.sort(key=lambda c: -c["score"])
    if cands:
        top = cands[0]["score"]
        cands = [c for c in cands if c["score"] >= 0.6 * top]
    return _dedupe(cands)[:MAX_CANDIDATES]


def _dedupe(cands: List[Dict]) -> List[Dict]:
    out = []
    for c in cands:
        if all(haversine_m((c["lat"], c["lon"]), (o["lat"], o["lon"])) > 300 for o in out):
            out.append(c)
    return out


def nearest_place(pt, pois: List[Dict]) -> str:
    best, bd = "", float("inf")
    for p in pois:
        if p["kind"] in ("village", "town") and p["name"]:
            d = haversine_m(pt, (p["lat"], p["lon"]))
            if d < bd:
                best, bd = p["name"], d
    return best


def pick_question(cands: List[Dict], pois: List[Dict], asked: List[str]) -> Optional[Dict]:
    """Find a nearby feature that is close to some candidates but not others; best split wins."""
    if len(cands) < 2:
        return None
    feats: Dict[str, Dict] = {}
    for c in cands:
        for p in pois:
            if haversine_m((c["lat"], c["lon"]), (p["lat"], p["lon"])) <= NEAR_M:
                key = p["id"] if p["name"] else "kind:" + p["kind"]
                f = feats.setdefault(key, {"key": key, "name": p["name"], "kind": p["kind"], "yes": set()})
                f["yes"].add(c["id"])
    n = len(cands)
    said_kinds = {m["kind"] for c in cands for m in c["matched"]}
    best, bscore = None, -9.0
    for f in feats.values():
        if f["key"] in asked:
            continue
        k = len(f["yes"])
        if k == 0 or k == n:
            continue
        split = 1 - abs(k - n / 2) / (n / 2)
        s = split - (0.6 if f["kind"] in said_kinds else 0) + (0.3 if f["name"] else 0) + (0.2 if f["kind"] in ("bridge", "fuel", "temple", "mosque", "church", "school", "toll_booth", "water", "canal", "river") else 0)
        if s > bscore:
            best, bscore = f, s
    if not best:
        return None
    return {"key": best["key"], "name": best["name"], "kind": best["kind"], "yes_ids": sorted(best["yes"]),
            "no_ids": sorted(c["id"] for c in cands if c["id"] not in best["yes"])}


def apply_answer(cands: List[Dict], q: Dict, answer: str) -> List[Dict]:
    if answer == "yes":
        keep = set(q["yes_ids"])
    elif answer == "no":
        keep = set(q["no_ids"])
    else:
        return cands
    return [c for c in cands if c["id"] in keep]

"""Real road graph and landmarks from the OpenStreetMap extract."""
import json
import math
from typing import Dict, List, Optional, Tuple

import networkx as nx

from .config import DATA

# Free-flow speeds (km/h) an ambulance can hold per road class; used for ETAs.
SPEED_KMH = {
    "motorway": 80, "trunk": 70, "primary": 55, "secondary": 45, "tertiary": 35,
    "unclassified": 25, "motorway_link": 40, "trunk_link": 40, "primary_link": 35,
    "secondary_link": 30, "tertiary_link": 25,
}


def haversine_m(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    d = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(d))


class Roads:
    def __init__(self, path=None):
        raw = json.load(open(path or DATA / "osm" / "roads.json"))["elements"]
        nodes = {e["id"]: (e["lat"], e["lon"]) for e in raw if e["type"] == "node"}
        g = nx.Graph()
        for e in raw:
            if e["type"] != "way":
                continue
            hw = e.get("tags", {}).get("highway", "unclassified")
            speed = SPEED_KMH.get(hw, 25) / 3.6
            ids = [n for n in e["nodes"] if n in nodes]
            for u, v in zip(ids, ids[1:]):
                dist = haversine_m(nodes[u], nodes[v])
                g.add_edge(u, v, length=dist, time=dist / speed, road=e.get("tags", {}).get("ref") or e.get("tags", {}).get("name") or hw)
        # keep the largest connected part so every route exists
        biggest = max(nx.connected_components(g), key=len)
        self.g = g.subgraph(biggest).copy()
        self.nodes = {n: nodes[n] for n in self.g.nodes}
        self._grid: Dict[Tuple[int, int], List[int]] = {}
        for n, (lat, lon) in self.nodes.items():
            self._grid.setdefault((int(lat * 100), int(lon * 100)), []).append(n)

    def nearest(self, lat: float, lon: float) -> int:
        best, bd = None, float("inf")
        ki, kj = int(lat * 100), int(lon * 100)
        for r in range(0, 6):
            for i in range(ki - r, ki + r + 1):
                for j in range(kj - r, kj + r + 1):
                    for n in self._grid.get((i, j), []):
                        d = haversine_m((lat, lon), self.nodes[n])
                        if d < bd:
                            best, bd = n, d
            if best is not None and r >= 1:
                break
        return best

    def route(self, a: Tuple[float, float], b: Tuple[float, float]) -> Dict:
        s, t = self.nearest(*a), self.nearest(*b)
        path = nx.shortest_path(self.g, s, t, weight="time")
        coords = [list(self.nodes[n]) for n in path]
        secs = [0.0]
        for u, v in zip(path, path[1:]):
            secs.append(secs[-1] + self.g[u][v]["time"])
        roads = []
        for u, v in zip(path, path[1:]):
            r = self.g[u][v]["road"]
            if not roads or roads[-1] != r:
                roads.append(r)
        length = sum(self.g[u][v]["length"] for u, v in zip(path, path[1:]))
        return {"coords": coords, "cum_secs": secs, "seconds": secs[-1], "meters": length, "roads": roads[:6]}


# Words people use for a kind of place map to OSM tags. The model normalises speech to these kinds.
KINDS = ["fuel", "hospital", "clinic", "school", "college", "place_of_worship", "bank", "shop", "restaurant",
         "bus_station", "police", "railway_station", "temple", "mosque", "church", "bridge", "water", "river", "canal", "village", "town",
         "toll_booth", "post_office", "hotel", "market", "attraction", "road"]


def _kind(t: Dict) -> Optional[str]:
    if t.get("barrier") == "toll_booth":
        return "toll_booth"
    if t.get("railway") == "station":
        return "railway_station"
    if t.get("bridge"):
        return "bridge"
    if t.get("waterway") in ("canal", "river"):
        return t["waterway"]
    if t.get("natural") == "water":
        return "water"
    if t.get("place") in ("village", "hamlet", "suburb", "neighbourhood"):
        return "village"
    if t.get("place") == "town":
        return "town"
    a = t.get("amenity")
    if a == "place_of_worship":
        return {"hindu": "temple", "muslim": "mosque", "christian": "church"}.get(t.get("religion"), "place_of_worship")
    if a in ("fuel", "hospital", "clinic", "school", "college", "place_of_worship", "bank", "restaurant",
             "bus_station", "police", "post_office", "marketplace"):
        return "market" if a == "marketplace" else a
    if a == "cafe":
        return "restaurant"
    if "shop" in t:
        return "shop"
    if t.get("tourism") in ("hotel", "guest_house", "hostel"):
        return "hotel"
    if t.get("tourism"):
        return "attraction"
    return None


def load_pois(path=None) -> List[Dict]:
    raw = json.load(open(path or DATA / "osm" / "pois.json"))["elements"]
    out = _road_features()
    for e in raw:
        t = e.get("tags", {})
        lat = e.get("lat") or (e.get("center") or {}).get("lat")
        lon = e.get("lon") or (e.get("center") or {}).get("lon")
        k = _kind(t)
        if lat is None or k is None:
            continue
        names = [t[x] for x in ("name", "name:en", "name:te", "name:hi", "alt_name", "old_name") if t.get(x)]
        out.append({"id": f"{e['type'][0]}{e['id']}", "kind": k, "name": names[0] if names else "", "names": names,
                    "lat": lat, "lon": lon})
    return out


def _road_features() -> List[Dict]:
    """Bridges and named highways come from the road extract itself."""
    raw = json.load(open(DATA / "osm" / "roads.json"))["elements"]
    nodes = {e["id"]: (e["lat"], e["lon"]) for e in raw if e["type"] == "node"}
    out = []
    for e in raw:
        t = e.get("tags", {})
        if e["type"] != "way" or t.get("bridge") != "yes":
            continue
        pts = [nodes[n] for n in e["nodes"] if n in nodes]
        if not pts:
            continue
        lat, lon = pts[len(pts) // 2]
        road = t.get("ref") or t.get("name") or ""
        out.append({"id": f"w{e['id']}", "kind": "bridge", "name": "", "names": [road] if road else [],
                    "road": road, "lat": lat, "lon": lon})
    return out

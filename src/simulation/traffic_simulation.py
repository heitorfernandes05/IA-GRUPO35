from __future__ import annotations

import json
import math
import random
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

DEFAULT_CENTER = (41.5496, -8.4200)

AFFECTED_HIGHWAYS = {
    "motorway",
    "motorway_link",
    "trunk",
    "trunk_link",
    "primary",
    "primary_link",
    "secondary",
    "secondary_link",
}

SPEEDS_KPH = {
    "motorway": 90,
    "motorway_link": 70,
    "trunk": 80,
    "trunk_link": 60,
    "primary": 70,
    "primary_link": 60,
    "secondary": 60,
    "secondary_link": 50,
    "tertiary": 50,
    "tertiary_link": 40,
    "residential": 30,
    "service": 20,
}


@dataclass
class EdgeProfile:
    key: str
    source: str
    target: str
    length_km: float | None
    base_speed_kph: float
    highway: str | None
    dist_km: float
    length_score: float = 0.0
    dist_score: float = 0.0


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = math.sin(d_lat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(
        math.radians(lat2)
    ) * math.sin(d_lon / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _edge_length_km(edge: Dict[str, Any]) -> float | None:
    length_km = edge.get("length_km")
    if length_km is None and edge.get("length") is not None:
        try:
            length_km = float(edge["length"]) / 1000.0
        except (TypeError, ValueError):
            return None
    if length_km is None:
        return None
    try:
        return float(length_km)
    except (TypeError, ValueError):
        return None


def _edge_speed_kph(edge: Dict[str, Any]) -> float:
    speed = edge.get("speed_kph")
    if speed is not None:
        try:
            return float(speed)
        except (TypeError, ValueError):
            pass
    highway = edge.get("highway")
    return float(SPEEDS_KPH.get(highway, 40))


def load_edge_profiles(
    graph_path: str | Path,
    center: Tuple[float, float] = DEFAULT_CENTER,
) -> List[EdgeProfile]:
    data = json.loads(Path(graph_path).read_text())
    nodes = {
        str(n["id"]): {
            "lat": float(n["lat"]),
            "lon": float(n["lon"]),
        }
        for n in data.get("nodes", [])
        if n.get("lat") is not None and n.get("lon") is not None
    }

    profiles: List[EdgeProfile] = []
    for edge in data.get("edges", []):
        src_id = str(edge.get("source"))
        tgt_id = str(edge.get("target"))
        if src_id not in nodes or tgt_id not in nodes:
            continue
        src = nodes[src_id]
        tgt = nodes[tgt_id]
        length_km = _edge_length_km(edge)
        base_speed = _edge_speed_kph(edge)
        mid_lat = (src["lat"] + tgt["lat"]) / 2
        mid_lon = (src["lon"] + tgt["lon"]) / 2
        dist_km = _haversine_km(mid_lat, mid_lon, center[0], center[1])
        profiles.append(
            EdgeProfile(
                key=f"{src_id}->{tgt_id}",
                source=src_id,
                target=tgt_id,
                length_km=length_km,
                base_speed_kph=base_speed,
                highway=edge.get("highway"),
                dist_km=dist_km,
            )
        )

    affected = [
        p for p in profiles
        if p.highway in AFFECTED_HIGHWAYS and p.length_km is not None
    ]
    if affected:
        min_len = min(p.length_km for p in affected if p.length_km is not None)
        max_len = max(p.length_km for p in affected if p.length_km is not None)
        max_dist = max(p.dist_km for p in affected) or 1.0
    else:
        min_len = max_len = None
        max_dist = 1.0

    for profile in profiles:
        if profile.highway in AFFECTED_HIGHWAYS:
            if profile.length_km is None or min_len is None or max_len is None:
                profile.length_score = 0.5
            elif max_len > min_len:
                profile.length_score = 1.0 - (profile.length_km - min_len) / (max_len - min_len)
                profile.length_score = max(0.0, min(1.0, profile.length_score))
            else:
                profile.length_score = 0.5
        else:
            profile.length_score = 0.0

        if profile.highway in AFFECTED_HIGHWAYS:
            profile.dist_score = 1.0 - (profile.dist_km / max_dist)
            profile.dist_score = max(0.0, min(1.0, profile.dist_score))
        else:
            profile.dist_score = 0.0

    return profiles


def build_traffic_payload(
    profiles: Iterable[EdgeProfile],
    now: float,
    period_s: float,
    rng: random.Random,
) -> Dict[str, Any]:
    global_factor = 0.5 + 0.5 * math.sin(2 * math.pi * (now / period_s))
    edges = []

    for profile in profiles:
        if profile.highway in AFFECTED_HIGHWAYS:
            base = 0.55 * profile.length_score + 0.45 * profile.dist_score
            noise = rng.uniform(-0.05, 0.05)
            factor = base * (0.6 + 0.4 * global_factor) + noise
            factor = max(0.0, min(1.0, factor))
        else:
            factor = 0.0

        speed_kph = max(1.0, profile.base_speed_kph * (1.0 - factor))
        travel_time_min = (
            (profile.length_km / speed_kph) * 60.0
            if speed_kph and profile.length_km is not None
            else None
        )
        edges.append(
            {
                "key": profile.key,
                "source": profile.source,
                "target": profile.target,
                "highway": profile.highway,
                "length_km": round(profile.length_km, 6) if profile.length_km is not None else None,
                "base_speed_kph": round(profile.base_speed_kph, 2),
                "factor": round(factor, 4),
                "speed_kph": round(speed_kph, 2),
                "travel_time_min": round(travel_time_min, 3) if travel_time_min is not None else None,
            }
        )

    return {
        "timestamp": int(now * 1000),
        "global_factor": round(global_factor, 4),
        "edges": edges,
    }


def start_traffic_writer(
    graph_path: str | Path,
    output_path: str | Path = "data/traffic_state.json",
    *,
    center: Tuple[float, float] = DEFAULT_CENTER,
    interval_s: float = 2.0,
    period_s: float = 300.0,
    seed: int = 42,
) -> None:
    profiles = load_edge_profiles(graph_path, center=center)
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    def _run() -> None:
        rng = random.Random(seed)
        while True:
            payload = build_traffic_payload(profiles, time.time(), period_s, rng)
            output.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
            time.sleep(interval_s)

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()

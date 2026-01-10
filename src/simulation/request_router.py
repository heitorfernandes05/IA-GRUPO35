from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from src.astar import astar_path, make_edge_cost, make_heuristic
from src.bfs import bfs_path
from src.dfs import dfs_path

DEFAULT_SPEED_KPH = 30.0


def _read_json(path: Path) -> Optional[dict]:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except (json.JSONDecodeError, OSError):
        return None


def _coerce_float(value: object) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _load_graph(
    graph_path: Path,
) -> Tuple[
    Dict[str, dict],
    Dict[str, List[str]],
    Dict[Tuple[str, str], float],
    Dict[Tuple[str, str], float],
    Dict[Tuple[str, str], float],
]:
    data = _read_json(graph_path) or {}
    nodes = {
        str(n["id"]): {"lat": float(n["lat"]), "lon": float(n["lon"])}
        for n in data.get("nodes", [])
        if n.get("lat") is not None and n.get("lon") is not None
    }
    adjacency: Dict[str, List[str]] = {nid: [] for nid in nodes}
    edge_length_km: Dict[Tuple[str, str], float] = {}
    edge_speed_kph: Dict[Tuple[str, str], float] = {}
    edge_time_min: Dict[Tuple[str, str], float] = {}

    for edge in data.get("edges", []):
        src = str(edge.get("source"))
        tgt = str(edge.get("target"))
        if src not in nodes or tgt not in nodes:
            continue
        adjacency[src].append(tgt)

        key = (src, tgt)
        length_km = _coerce_float(edge.get("length_km"))
        if length_km is None and edge.get("length") is not None:
            length_km = _coerce_float(edge.get("length")) / 1000.0
        if length_km is not None:
            edge_length_km[key] = length_km

        speed = edge.get("speed_kph")
        if speed is None:
            speed = edge.get("speed_km/h")
        speed = _coerce_float(speed)
        if speed is not None:
            edge_speed_kph[key] = speed

        travel_time = _coerce_float(edge.get("travel_time_min"))
        if travel_time is not None:
            edge_time_min[key] = travel_time

    return nodes, adjacency, edge_length_km, edge_speed_kph, edge_time_min


def _load_traffic(traffic_path: Path) -> Dict[Tuple[str, str], dict]:
    data = _read_json(traffic_path) or {}
    traffic_edges = {}
    for edge in data.get("edges", []):
        src = str(edge.get("source"))
        tgt = str(edge.get("target"))
        traffic_edges[(src, tgt)] = edge
    return traffic_edges


def _merge_edges(
    base_length: Dict[Tuple[str, str], float],
    base_speed: Dict[Tuple[str, str], float],
    base_time: Dict[Tuple[str, str], float],
    traffic_edges: Dict[Tuple[str, str], dict],
) -> Tuple[
    Dict[Tuple[str, str], float],
    Dict[Tuple[str, str], float],
    Dict[Tuple[str, str], float],
]:
    length_km = dict(base_length)
    speed_kph = dict(base_speed)
    time_min = dict(base_time)

    for key, edge in traffic_edges.items():
        length = _coerce_float(edge.get("length_km"))
        if length is not None:
            length_km[key] = length
        speed = _coerce_float(edge.get("speed_kph"))
        if speed is not None:
            speed_kph[key] = speed
        travel_time = _coerce_float(edge.get("travel_time_min"))
        if travel_time is not None:
            time_min[key] = travel_time

    return length_km, speed_kph, time_min


def _edge_time_min(
    key: Tuple[str, str],
    edge_time_min: Dict[Tuple[str, str], float],
    edge_length_km: Dict[Tuple[str, str], float],
    edge_speed_kph: Dict[Tuple[str, str], float],
    default_speed_kph: float,
) -> Optional[float]:
    time_min = edge_time_min.get(key)
    if time_min is not None:
        return time_min
    length_km = edge_length_km.get(key)
    if length_km is None:
        return None
    speed = edge_speed_kph.get(key, default_speed_kph)
    if speed <= 0:
        return None
    return (length_km / speed) * 60.0


def _path_metrics(
    path: List[str],
    edge_time_min: Dict[Tuple[str, str], float],
    edge_length_km: Dict[Tuple[str, str], float],
    edge_speed_kph: Dict[Tuple[str, str], float],
    cost_per_km: float,
) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    if len(path) < 2:
        return None, None, None
    total_km = 0.0
    total_time = 0.0
    for src, tgt in zip(path, path[1:]):
        key = (src, tgt)
        length_km = edge_length_km.get(key)
        if length_km is not None:
            total_km += length_km
        time_min = _edge_time_min(key, edge_time_min, edge_length_km, edge_speed_kph, DEFAULT_SPEED_KPH)
        if time_min is not None:
            total_time += time_min
    total_cost = total_time + (total_km * cost_per_km)
    return total_km, total_time, total_cost


def _load_cost_per_km(*paths: Path) -> float:
    values: List[float] = []
    for path in paths:
        data = _read_json(path)
        if not data:
            continue
        if isinstance(data, dict) and "vehicles" in data:
            data = data.get("vehicles", [])
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list):
            continue
        for item in data:
            if not isinstance(item, dict):
                continue
            value = item.get("cost_per_km")
            if value is None:
                value = item.get("consumption_cost")
            value = _coerce_float(value)
            if value is not None:
                values.append(value)
        if values:
            break
    if not values:
        return 0.2
    return sum(values) / len(values)


def _normalize_algorithm(raw: str | None) -> str:
    if not raw:
        return "A*"
    return raw.strip().upper().replace("ASTAR", "A*")


def _resolve_algorithm(raw: str | None) -> str:
    algo = _normalize_algorithm(raw)
    if algo in {"BFS", "DFS", "A*", "NENHUM"}:
        return algo
    return "A*"


def _load_algorithm_state(path: Path) -> str:
    data = _read_json(path) or {}
    return _resolve_algorithm(data.get("algorithm"))


def start_request_router(
    graph_path: str | Path,
    *,
    requests_path: str | Path = "data/requests_state.json",
    traffic_path: str | Path = "data/traffic_state.json",
    output_path: str | Path = "data/request_path.json",
    algorithm_state_path: str | Path = "data/algorithm_state.json",
    fleet_state_path: str | Path = "data/fleet_state.json",
    fleet_demo_path: str | Path = "data/fleet_demo.json",
    interval_s: float = 1.0,
) -> None:
    graph_path = Path(graph_path)
    requests_path = Path(requests_path)
    traffic_path = Path(traffic_path)
    output_path = Path(output_path)
    algorithm_state_path = Path(algorithm_state_path)
    fleet_state_path = Path(fleet_state_path)
    fleet_demo_path = Path(fleet_demo_path)

    nodes, adjacency, base_length, base_speed, base_time = _load_graph(graph_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    def _run() -> None:
        while True:
            algorithm = _load_algorithm_state(algorithm_state_path)
            if algorithm == "NENHUM":
                time.sleep(interval_s)
                continue

            traffic_edges = _load_traffic(traffic_path)
            length_km, speed_kph, time_min = _merge_edges(
                base_length, base_speed, base_time, traffic_edges
            )
            cost_per_km = _load_cost_per_km(fleet_state_path, fleet_demo_path)

            request_data = _read_json(requests_path) or {}
            requests = request_data.get("requests", [])
            if not isinstance(requests, list):
                requests = []

            existing_payload = _read_json(output_path) or {}
            existing_entries = {
                entry.get("request_id"): entry
                for entry in existing_payload.get("requests", [])
                if isinstance(entry, dict) and entry.get("request_id")
            }

            changed = False

            edge_cost = make_edge_cost(
                edge_time_min=time_min,
                edge_length_km=length_km,
                edge_speed_kph=speed_kph,
                cost_per_km=cost_per_km,
            )
            heuristic = make_heuristic(
                nodes=nodes,
                adjacency=adjacency,
                edge_time_min=time_min,
                edge_length_km=length_km,
                edge_speed_kph=speed_kph,
                cost_per_km=cost_per_km,
            )

            for req in requests:
                if not isinstance(req, dict):
                    continue
                if req.get("status") != "ongoing":
                    continue
                req_id = req.get("request_id")
                if not req_id or req_id in existing_entries:
                    continue
                pickup = str(req.get("pickup"))
                dropoff = str(req.get("dropoff"))
                if pickup not in adjacency or dropoff not in adjacency:
                    continue

                if algorithm == "BFS":
                    path = bfs_path(adjacency, pickup, dropoff)
                elif algorithm == "DFS":
                    path = dfs_path(adjacency, pickup, dropoff)
                else:
                    path = astar_path(
                        adjacency,
                        pickup,
                        dropoff,
                        edge_cost=edge_cost,
                        heuristic=heuristic,
                    )

                dist_km, time_cost, cost = _path_metrics(
                    path,
                    time_min,
                    length_km,
                    speed_kph,
                    cost_per_km,
                )
                existing_entries[req_id] = {
                    "request_id": req_id,
                    "algorithm": algorithm,
                    "pickup": pickup,
                    "dropoff": dropoff,
                    "path": path,
                    "distance_km": dist_km,
                    "time_min": time_cost,
                    "cost": cost,
                    "computed_at": int(time.time() * 1000),
                }
                changed = True

            if changed:
                payload = {
                    "timestamp": int(time.time() * 1000),
                    "requests": list(existing_entries.values()),
                }
                output_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False))

            time.sleep(interval_s)

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()

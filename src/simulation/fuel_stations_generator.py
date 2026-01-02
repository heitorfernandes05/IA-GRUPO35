from __future__ import annotations

import json
import math
import random
from pathlib import Path
from typing import Dict, List, Sequence, Set


def _haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1 = a
    lat2, lon2 = b
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    lat1 = math.radians(lat1)
    lat2 = math.radians(lat2)
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def _load_graph(graph_path: Path):
    data = json.loads(graph_path.read_text())
    nodes = {
        str(n["id"]): {
            "lat": float(n["lat"]),
            "lon": float(n["lon"]),
        }
        for n in data.get("nodes", [])
    }
    adjacency: Dict[str, List[str]] = {nid: [] for nid in nodes}
    for e in data.get("edges", []):
        src = str(e.get("source"))
        tgt = str(e.get("target"))
        if src in nodes and tgt in nodes:
            adjacency[src].append(tgt)
            adjacency[tgt].append(src)
    return nodes, adjacency


def _load_request_candidates(path: Path) -> Set[str]:
    if not path.exists():
        return set()
    data = json.loads(path.read_text())
    if not isinstance(data, list):
        return set()
    return {str(item.get("id")) for item in data if item.get("id") is not None}


def _is_roundabout_candidate(
    node_id: str,
    nodes: Dict[str, dict],
    adjacency: Dict[str, List[str]],
) -> bool:
    neighbors = adjacency.get(node_id, [])
    if len(neighbors) < 2:
        return False
    center = (nodes[node_id]["lat"], nodes[node_id]["lon"])
    close_neighbors = [
        n for n in neighbors
        if _haversine_km((nodes[n]["lat"], nodes[n]["lon"]), center) <= 0.08
    ]
    if len(close_neighbors) < 2:
        return False
    max_depth = 6
    allowed_radius = 0.12
    allowed = {
        nid for nid in nodes
        if _haversine_km((nodes[nid]["lat"], nodes[nid]["lon"]), center) <= allowed_radius
    }
    for start in close_neighbors:
        if start not in allowed:
            continue
        visited = {node_id, start}
        queue = [(start, 0)]
        while queue:
            current, depth = queue.pop(0)
            if depth >= max_depth:
                continue
            for nxt in adjacency.get(current, []):
                if nxt in visited or nxt not in allowed or nxt == node_id:
                    continue
                if nxt in close_neighbors:
                    return True
                visited.add(nxt)
                queue.append((nxt, depth + 1))
    return False


def _far_enough(
    node_id: str,
    nodes: Dict[str, dict],
    selected: Sequence[str],
    min_distance_km: float,
) -> bool:
    base = (nodes[node_id]["lat"], nodes[node_id]["lon"])
    for other in selected:
        other_coord = (nodes[other]["lat"], nodes[other]["lon"])
        if _haversine_km(base, other_coord) < min_distance_km:
            return False
    return True


def generate_fuel_stations(
    nodes: Dict[str, dict],
    adjacency: Dict[str, List[str]],
    exclude_ids: Set[str],
    rng: random.Random,
    *,
    gas_count: int = 25,
    charge_count: int = 25,
    min_distance_km: float = 0.15,
) -> List[dict]:
    total = gas_count + charge_count
    eligible = [
        node_id
        for node_id, neighbors in adjacency.items()
        if neighbors and node_id not in exclude_ids
    ]
    rng.shuffle(eligible)

    selected: List[str] = []
    blocked: Set[str] = set()
    roundabout_cache: Dict[str, bool] = {}

    for node_id in eligible:
        if len(selected) >= total:
            break
        if node_id in blocked:
            continue
        if roundabout_cache.get(node_id) is None:
            roundabout_cache[node_id] = _is_roundabout_candidate(node_id, nodes, adjacency)
        if roundabout_cache[node_id]:
            continue
        if not _far_enough(node_id, nodes, selected, min_distance_km):
            continue
        selected.append(node_id)
        blocked.add(node_id)
        blocked.update(adjacency.get(node_id, []))

    rng.shuffle(selected)
    stations = []
    for idx, node_id in enumerate(selected):
        station_type = "fuel" if idx < gas_count else "charge"
        node = nodes[node_id]
        stations.append(
            {
                "id": node_id,
                "lat": node["lat"],
                "lon": node["lon"],
                "type": station_type,
            }
        )
    return stations


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Generate fuel/charge stations")
    parser.add_argument("--graph", type=Path, default=Path("data/filtered_graph.json"))
    parser.add_argument("--requests", type=Path, default=Path("data/request_candidates.json"))
    parser.add_argument("--output", type=Path, default=Path("data/fuel_stations.json"))
    parser.add_argument("--gas-count", type=int, default=25)
    parser.add_argument("--charge-count", type=int, default=25)
    parser.add_argument("--min-distance-km", type=float, default=0.15)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    nodes, adjacency = _load_graph(args.graph)
    exclude_ids = _load_request_candidates(args.requests)
    stations = generate_fuel_stations(
        nodes,
        adjacency,
        exclude_ids,
        random.Random(args.seed),
        gas_count=args.gas_count,
        charge_count=args.charge_count,
        min_distance_km=args.min_distance_km,
    )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(stations, indent=2, ensure_ascii=False))
    print(f"Saved {len(stations)} stations to {args.output}")


if __name__ == "__main__":
    main()

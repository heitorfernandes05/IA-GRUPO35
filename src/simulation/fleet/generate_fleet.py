"""Generate a demo taxi fleet on top of a filtered graph."""
from __future__ import annotations

import json
import random
import time
from pathlib import Path
from typing import Dict, List, Tuple

MIN_AUTONOMY_ELECTRIC = 40.0
MIN_AUTONOMY_COMBUSTION = 35.0
DEFAULT_SPEED_KPH = 30.0


def load_graph(graph_path: Path) -> Tuple[Dict[str, dict], Dict[str, List[str]], Dict[str, float]]:
    data = json.loads(graph_path.read_text())
    nodes = {str(node["id"]): node for node in data["nodes"]}
    edges = data.get("edges", [])
    adjacency: Dict[str, List[str]] = {nid: [] for nid in nodes}
    edge_speed: Dict[str, float] = {}
    for edge in edges:
        src = str(edge.get("source"))
        tgt = str(edge.get("target"))
        if src not in adjacency:
            adjacency[src] = []
        adjacency[src].append(tgt)
        speed = edge.get("speed_kph") or edge.get("speed")
        try:
            speed_val = float(speed)
            if speed_val <= 0:
                speed_val = DEFAULT_SPEED_KPH
        except (TypeError, ValueError):
            speed_val = DEFAULT_SPEED_KPH
        edge_speed[f"{src}->{tgt}"] = speed_val
    return nodes, adjacency, edge_speed


def _seed_motion_state(
    start: str,
    adjacency: Dict[str, List[str]],
    nodes: Dict[str, dict],
    rng: random.Random,
) -> tuple[str | None, float, float, float, float]:
    neighbors = adjacency.get(start, [])
    target = None
    if neighbors:
        target = rng.choice(neighbors)
    progress = rng.uniform(0.0, 0.4)
    speed = rng.uniform(0.2, 0.6)
    base = nodes[start]
    lon = float(base["lon"])
    lat = float(base["lat"])
    if target and target in nodes:
        dst = nodes[target]
        lon += (float(dst["lon"]) - lon) * progress
        lat += (float(dst["lat"]) - lat) * progress
    return target, progress, speed, lon, lat


def generate_fleet(
    nodes: Dict[str, dict],
    adjacency: Dict[str, List[str]],
    edge_speed: Dict[str, float],
    count: int = 10,
) -> List[dict]:
    node_ids = list(nodes.keys())
    fleet = []
    rng = random.Random(42)
    capacity_plan = {
        "elétrico": [4] * 5 + [6] * 3 + [8] * 2,
        "combustão": [4] * 5 + [6] * 3 + [8] * 2,
    }
    capacity_index = {key: 0 for key in capacity_plan}
    for i in range(count):
        vehicle_type = "elétrico" if i % 2 == 0 else "combustão"
        node_id = node_ids[(i * 7) % len(node_ids)]
        plan = capacity_plan[vehicle_type]
        idx = capacity_index[vehicle_type]
        capacity = plan[idx] if idx < len(plan) else plan[-1]
        capacity_index[vehicle_type] = idx + 1
        if vehicle_type == "elétrico":
            autonomy_max = rng.uniform(200.0, 250.0)
            min_autonomy = MIN_AUTONOMY_ELECTRIC
            base_consumption = rng.uniform(0.22, 0.35)
            consumption_cost = rng.uniform(0.08, 0.16)
        else:
            autonomy_max = rng.uniform(250.0, 300.0)
            min_autonomy = MIN_AUTONOMY_COMBUSTION
            base_consumption = rng.uniform(0.10, 0.18)
            consumption_cost = rng.uniform(0.18, 0.35)

        if rng.random() < 0.4:
            initial_autonomy = rng.uniform(min_autonomy + 0.1 * (autonomy_max - min_autonomy), min_autonomy + 0.9 * (autonomy_max - min_autonomy))
        else:
            initial_autonomy = rng.uniform(min_autonomy, autonomy_max)
        target, progress, speed, lon, lat = _seed_motion_state(
            node_id, adjacency, nodes, rng
        )
        speed_factor = 0.8 + max(0.0, min(1.0, speed)) * 0.6
        edge_key = f"{node_id}->{target}" if target else None
        edge_kph = edge_speed.get(edge_key, DEFAULT_SPEED_KPH) if edge_key else None
        current_speed_kph = edge_kph * speed_factor if edge_kph is not None else None
        vehicle_id = f"TX-{i:02d}"
        fleet.append(
            {
                "id": vehicle_id,
                "type": vehicle_type,
                "capacity": capacity,
                "autonomy_max": autonomy_max,
                "min_autonomy": min_autonomy,
                "initial_autonomy": initial_autonomy,
                "base_consumption": base_consumption,
                "consumption_cost": consumption_cost,
                "request_id": None,
                "state": "idle",
                "route": [],
                "route_to_pickup": [],
                "route_to_dropoff": [],
                "route_phase": None,
                "route_index": 0,
                "current_speed_kph": current_speed_kph,
                "current_autonomy": initial_autonomy,
                "consumption": base_consumption,
                "lon": lon,
                "lat": lat,
                "current": node_id,
                "target": target,
                "previous": None,
                "progress": progress,
                "speed": speed,
            }
        )
    return fleet


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Generate demo taxi fleet")
    parser.add_argument("--graph", type=Path, default=Path("data/filtered_graph.json"))
    parser.add_argument("--output", type=Path, default=Path("data/fleet_demo.json"))
    parser.add_argument("--count", type=int, default=20)
    args = parser.parse_args()

    nodes, adjacency, edge_speed = load_graph(args.graph)
    fleet = generate_fleet(nodes, adjacency, edge_speed, args.count)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(
            {"timestamp": int(time.time() * 1000), "vehicles": fleet},
            indent=2,
            ensure_ascii=False,
        )
    )
    print(f"Generated {len(fleet)} vehicles at {args.output}")


if __name__ == "__main__":
    main()

"""Generate a demo taxi fleet on top of a filtered graph."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import List


@dataclass
class Vehicle:
    vehicle_id: str
    vehicle_type: str  # elétrico or combustão
    capacity: int
    autonomy_max: float
    autonomy_current: float
    cost_per_km: float
    location_id: str


def load_graph(graph_path: Path):
    data = json.loads(graph_path.read_text())
    nodes = {node["id"]: node for node in data["nodes"]}
    return nodes


def generate_fleet(nodes: dict, count: int = 10) -> List[Vehicle]:
    node_ids = list(nodes.keys())
    fleet = []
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
        autonomy_max = 200.0 if vehicle_type == "elétrico" else 500.0
        autonomy_current = autonomy_max * 0.6
        cost_per_km = 0.15 if vehicle_type == "elétrico" else 0.3
        fleet.append(
            Vehicle(
                vehicle_id=f"TX-{i:02d}",
                vehicle_type=vehicle_type,
                capacity=capacity,
                autonomy_max=autonomy_max,
                autonomy_current=autonomy_current,
                cost_per_km=cost_per_km,
                location_id=node_id,
            )
        )
    return fleet


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Generate demo taxi fleet")
    parser.add_argument("--graph", type=Path, default=Path("data/filtered_graph.json"))
    parser.add_argument("--output", type=Path, default=Path("data/fleet_demo.json"))
    parser.add_argument("--count", type=int, default=20)
    args = parser.parse_args()

    nodes = load_graph(args.graph)
    fleet = generate_fleet(nodes, args.count)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps([vehicle.__dict__ for vehicle in fleet], indent=2, ensure_ascii=False)
    )
    print(f"Generated {len(fleet)} vehicles at {args.output}")


if __name__ == "__main__":
    main()

"""Pequeno utilitário para testar o algoritmo greedy de atribuição."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from src.greedy_assignment import (
    Assignment,
    Request,
    Taxi,
    apply_traffic_to_graph,
    build_directed_graph,
    greedy_assign_requests,
    load_traffic_speeds,
)


def _load_nodes(path: Path) -> dict:
    data = json.loads(path.read_text())
    nodes = {str(n["id"]): n for n in data.get("nodes", [])}
    edges = data.get("edges", [])
    return nodes, edges


def _load_fleet(path: Path) -> list[Taxi]:
    raw = json.loads(path.read_text())
    vehicles = raw.get("vehicles") if isinstance(raw, dict) else raw
    mapped: list[Taxi] = []
    for v in vehicles:
        state = v.get("state")
        occupied = state == "occupied" if state else False
        mapped.append(
            Taxi(
                vehicle_id=v.get("vehicle_id") or v.get("id"),
                location_id=v.get("location_id") or v.get("current"),
                vehicle_type=v.get("vehicle_type") or v.get("type", "desconhecido"),
                capacity=v.get("capacity"),
                autonomy_km=v.get("autonomy_max")
                or v.get("autonomy_current")
                or v.get("current_autonomy"),
                occupied=occupied,
            )
        )
    return mapped


def _build_demo_requests(fleet: list[Taxi]) -> list[Request]:
    pairs = [
        (0, 1, "urgent", True, 8),
        (2, 3, "normal", False, 15),
        (4, 5, "premium", True, 12),
    ]
    requests: list[Request] = []
    for idx, (a, b, priority, eco_pref, max_wait) in enumerate(pairs, start=1):
        if max(a, b) >= len(fleet):
            break
        requests.append(
            Request(
                request_id=f"REQ-DEMO-{idx}",
                pickup_id=fleet[a].location_id,
                dropoff_id=fleet[b].location_id,
                priority=priority,
                max_wait_min=max_wait,
                eco_pref=eco_pref,
                passengers=2,
                created_at_ms=time.time() * 1000.0,
            )
        )
    return requests


def _print_assignments(assignments: list[Assignment]) -> None:
    if not assignments:
        print("Sem atribuições possíveis.")
        return
    for a in assignments:
        print(
            f"{a.request_id} -> {a.vehicle_id} | "
            f"score={a.score:.3f} | ETA={a.eta_min:.1f} min | "
            f"deadhead={a.deadhead_km:.2f} km | trip={a.trip_km:.2f} km"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Demo do algoritmo greedy de atribuição.")
    parser.add_argument("--graph", default="data/filtered_graph.json", type=Path)
    parser.add_argument("--fleet", default="data/fleet_demo.json", type=Path)
    parser.add_argument("--avg-speed", default=28.0, type=float, help="Velocidade média (km/h) para ETA.")
    parser.add_argument("--traffic", default="data/traffic_state.json", type=Path)
    args = parser.parse_args()

    nodes, edges = _load_nodes(args.graph)
    speeds = load_traffic_speeds(args.traffic)
    graph = apply_traffic_to_graph(build_directed_graph(nodes, edges), speeds)
    fleet = _load_fleet(args.fleet)
    requests = _build_demo_requests(fleet)

    assignments = greedy_assign_requests(
        fleet, requests, nodes, avg_speed_kph=args.avg_speed, graph=graph
    )
    _print_assignments(assignments)


if __name__ == "__main__":
    main()

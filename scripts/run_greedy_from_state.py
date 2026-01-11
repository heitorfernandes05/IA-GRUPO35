"""Executa o greedy usando o estado corrente do dashboard (fleet/requests)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import List

from src.greedy_assignment import (
    Request,
    Taxi,
    apply_traffic_to_graph,
    build_directed_graph,
    greedy_assign_requests,
    load_traffic_speeds,
)


def _load_nodes(path: Path) -> dict:
    data = json.loads(path.read_text())
    return {str(n["id"]): n for n in data.get("nodes", [])}, data.get("edges", [])


def _load_fleet(path: Path) -> List[Taxi]:
    data = json.loads(path.read_text())
    vehicles = data.get("vehicles") if isinstance(data, dict) else data
    mapped: List[Taxi] = []
    for v in vehicles:
        state = v.get("state")
        occupied = state == "occupied" if state else False
        mapped.append(
            Taxi(
                vehicle_id=v.get("id") or v.get("vehicle_id"),
                location_id=v.get("current") or v.get("location_id"),
                vehicle_type=v.get("type") or v.get("vehicle_type", "desconhecido"),
                capacity=v.get("capacity"),
                autonomy_km=None,
                occupied=occupied,
            )
        )
    return mapped


def _load_requests(path: Path, *, only_pending: bool = True) -> List[Request]:
    data = json.loads(path.read_text())
    items = data.get("requests") if isinstance(data, dict) else data
    requests: List[Request] = []
    for req in items:
        status = req.get("status", "pending")
        if only_pending and status != "pending":
            continue
        requests.append(
            Request(
                request_id=req.get("request_id"),
                pickup_id=req.get("pickup"),
                dropoff_id=req.get("dropoff"),
                priority=req.get("priority", "normal"),
                passengers=req.get("passengers", 1),
                created_at_ms=req.get("created_at"),
                max_wait_min=None,
                eco_pref=req.get("priority") == "premium",
            )
        )
    return requests


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Corre o algoritmo greedy com os estados atuais do dashboard."
    )
    parser.add_argument("--graph", type=Path, default=Path("data/filtered_graph.json"))
    parser.add_argument("--fleet-state", type=Path, default=Path("data/fleet_state.json"))
    parser.add_argument(
        "--requests-state", type=Path, default=Path("data/requests_state.json")
    )
    parser.add_argument("--avg-speed", type=float, default=28.0, help="km/h para ETA até pickup")
    parser.add_argument(
        "--include-ongoing",
        action="store_true",
        help="Se definido, inclui pedidos em andamento no matching.",
    )
    parser.add_argument("--traffic", type=Path, default=Path("data/traffic_state.json"))
    args = parser.parse_args()

    nodes, edges = _load_nodes(args.graph)
    speeds = load_traffic_speeds(args.traffic)
    graph = apply_traffic_to_graph(build_directed_graph(nodes, edges), speeds)
    fleet = _load_fleet(args.fleet_state)
    requests = _load_requests(args.requests_state, only_pending=not args.include_ongoing)

    assignments = greedy_assign_requests(
        fleet, requests, nodes, avg_speed_kph=args.avg_speed, graph=graph
    )

    if not assignments:
        print("Nenhuma atribuição encontrada.")
        return

    for a in assignments:
        print(
            f"{a.request_id} -> {a.vehicle_id} | "
            f"score={a.score:.3f} | ETA={a.eta_min:.1f} min | "
            f"deadhead={a.deadhead_km:.2f} km | trip={a.trip_km:.2f} km"
        )


if __name__ == "__main__":
    main()

"""Loop que lê pedidos/frota e atribui pedidos via greedy, escrevendo rotas dirigidas."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

import networkx as nx

from src.greedy_assignment import (
    Request,
    Taxi,
    apply_traffic_to_graph,
    build_directed_graph,
    greedy_assign_requests,
    load_traffic_speeds,
)
from src.hill_climbing_assignment import hill_climb_assign_requests
from src.simulated_annealing_assignment import simulated_annealing_assign_requests


def _load_graph(path: Path) -> tuple[Dict[str, dict], Iterable[dict], nx.DiGraph]:
    data = json.loads(path.read_text())
    nodes = {str(n["id"]): n for n in data.get("nodes", [])}
    edges = data.get("edges", [])
    graph = build_directed_graph(nodes, edges)
    return nodes, edges, graph


def _load_fleet(path: Path) -> List[dict]:
    data = json.loads(path.read_text())
    return data.get("vehicles", []) if isinstance(data, dict) else data


def _load_requests(path: Path) -> tuple[List[dict], List[dict]]:
    data = json.loads(path.read_text())
    if isinstance(data, dict):
        return data.get("requests", []), data.get("active_nodes", [])
    return data, []


def _shortest_path(graph: nx.DiGraph, src: str, dst: str) -> List[str]:
    try:
        return nx.shortest_path(graph, str(src), str(dst), weight="length_km")
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        return []


def _eligible_taxis(fleet: List[dict]) -> List[Taxi]:
    taxis: List[Taxi] = []
    for v in fleet:
        state = v.get("state") or ("occupied" if v.get("occupied") else "idle")
        if state != "idle":
            continue
        taxis.append(
            Taxi(
                vehicle_id=v.get("id") or v.get("vehicle_id"),
                location_id=v.get("current") or v.get("location_id"),
                vehicle_type=v.get("type") or v.get("vehicle_type", "desconhecido"),
                capacity=v.get("capacity"),
                autonomy_km=None,
                occupied=False,
            )
        )
    return taxis


def _pending_requests(requests: List[dict]) -> List[Request]:
    pending: List[Request] = []
    for req in requests:
        if req.get("status", "pending") not in ("pending",):
            continue
        pending.append(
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
    return pending


def _apply_assignments(
    fleet: List[dict],
    requests: List[dict],
    assignments,
    graph: nx.DiGraph,
) -> bool:
    changed = False
    fleet_by_id = {v.get("id") or v.get("vehicle_id"): v for v in fleet}
    request_by_id = {r.get("request_id"): r for r in requests}
    for a in assignments:
        taxi = fleet_by_id.get(a.vehicle_id)
        req = request_by_id.get(a.request_id)
        if not taxi or not req:
            continue
        # skip if already tied to another request
        if taxi.get("request_id"):
            continue
        route_pickup = _shortest_path(graph, taxi.get("current"), req.get("pickup"))
        route_dropoff = _shortest_path(graph, req.get("pickup"), req.get("dropoff"))
        if len(route_pickup) < 2 or len(route_dropoff) < 2:
            continue
        taxi["request_id"] = req.get("request_id")
        taxi["state"] = "assigned"
        taxi["occupied"] = False
        taxi["route_phase"] = "pickup"
        taxi["route"] = route_pickup
        taxi["route_to_pickup"] = route_pickup
        taxi["route_to_dropoff"] = route_dropoff
        taxi["route_index"] = 0
        taxi["progress"] = 0.0
        taxi["target"] = route_pickup[1]
        req["status"] = "assigned"
        req["assigned_to"] = taxi["id"]
        req["assigned_at"] = int(time.time() * 1000)
        changed = True
    return changed


def run_assignment_once(
    nodes: Dict[str, dict],
    graph: nx.DiGraph,
    fleet_path: Path,
    requests_path: Path,
    avg_speed_kph: float,
) -> bool:
    """Single pass: load states, assign, and persist."""
    fleet = _load_fleet(fleet_path)
    requests, active_nodes = _load_requests(requests_path)
    taxis = _eligible_taxis(fleet)
    pending = _pending_requests(requests)
    if not (taxis and pending):
        return False

    assignments = greedy_assign_requests(
        taxis, pending, nodes, avg_speed_kph=avg_speed_kph, graph=graph
    )
    changed = _apply_assignments(fleet, requests, assignments, graph)
    if not changed:
        return False

    now = int(time.time() * 1000)
    fleet_path.write_text(
        json.dumps({"timestamp": now, "vehicles": fleet}, indent=2, ensure_ascii=False)
    )
    requests_path.write_text(
        json.dumps(
            {
                "timestamp": now,
                "requests": requests,
                "active_nodes": active_nodes,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return True


def assignment_loop_thread(
    graph_path: Path,
    fleet_state: Path,
    requests_state: Path,
    avg_speed_kph: float,
    interval: float,
    algorithm: str,
    stop_event,
) -> None:
    nodes, edges, _ = _load_graph(graph_path)
    while not stop_event.is_set():
        try:
            speeds = load_traffic_speeds("data/traffic_state.json")
            graph = apply_traffic_to_graph(build_directed_graph(nodes, edges), speeds)
            if algorithm in {"hill_climbing", "simulated_annealing"}:
                fleet = _load_fleet(fleet_state)
                requests, active_nodes = _load_requests(requests_state)
                taxis = _eligible_taxis(fleet)
                pending = _pending_requests(requests)
                if taxis and pending:
                    if algorithm == "hill_climbing":
                        assigns = hill_climb_assign_requests(
                            taxis,
                            pending,
                            nodes,
                            avg_speed_kph=avg_speed_kph,
                            graph=graph,
                        )
                    else:
                        assigns = simulated_annealing_assign_requests(
                            taxis,
                            pending,
                            nodes,
                            avg_speed_kph=avg_speed_kph,
                            graph=graph,
                        )
                    changed = _apply_assignments(fleet, requests, assigns, graph)
                    if changed:
                        now = int(time.time() * 1000)
                        Path(fleet_state).write_text(
                            json.dumps({"timestamp": now, "vehicles": fleet}, indent=2, ensure_ascii=False)
                        )
                        Path(requests_state).write_text(
                            json.dumps(
                                {
                                    "timestamp": now,
                                    "requests": requests,
                                    "active_nodes": active_nodes,
                                },
                                indent=2,
                                ensure_ascii=False,
                            )
                        )
            else:
                run_assignment_once(nodes, graph, fleet_state, requests_state, avg_speed_kph)
        except Exception:
            # ignore and keep trying
            pass
        stop_event.wait(interval)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Loop de atribuição greedy escrevendo estados para o dashboard."
    )
    parser.add_argument("--graph", type=Path, default=Path("data/filtered_graph.json"))
    parser.add_argument("--fleet-state", type=Path, default=Path("data/fleet_state.json"))
    parser.add_argument(
        "--requests-state", type=Path, default=Path("data/requests_state.json")
    )
    parser.add_argument("--avg-speed", type=float, default=28.0)
    parser.add_argument("--interval", type=float, default=1.5, help="Segundos entre iterações.")
    parser.add_argument("--once", action="store_true", help="Corre apenas uma iteração.")
    args = parser.parse_args()

    nodes, edges, _ = _load_graph(args.graph)

    while True:
        try:
            fleet = _load_fleet(args.fleet_state)
            requests, active_nodes = _load_requests(args.requests_state)
        except OSError:
            time.sleep(args.interval)
            continue

        speeds = load_traffic_speeds("data/traffic_state.json")
        graph = apply_traffic_to_graph(build_directed_graph(nodes, edges), speeds)

        taxis = _eligible_taxis(fleet)
        pending = _pending_requests(requests)
        if taxis and pending:
            assignments = greedy_assign_requests(
                taxis, pending, nodes, avg_speed_kph=args.avg_speed, graph=graph
            )
            changed = _apply_assignments(fleet, requests, assignments, graph)
            if changed:
                now = int(time.time() * 1000)
                Path(args.fleet_state).write_text(
                    json.dumps({"timestamp": now, "vehicles": fleet}, indent=2, ensure_ascii=False)
                )
                Path(args.requests_state).write_text(
                    json.dumps(
                        {
                            "timestamp": now,
                            "requests": requests,
                            "active_nodes": active_nodes,
                        },
                        indent=2,
                        ensure_ascii=False,
                    )
                )

        if args.once:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()

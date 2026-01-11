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
<<<<<<< HEAD
from src.hill_climbing_assignment import hill_climb_assign_requests
from src.simulated_annealing_assignment import simulated_annealing_assign_requests
from src.informed_assignment import informed_assign_requests
from src import astar as astar_mod
from src import bfs as bfs_mod
from src import dfs as dfs_mod
from src.simulated_annealing_assignment import simulated_annealing_assign_requests
=======
>>>>>>> bc07117 (Pedidos)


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


def _build_adjacency(edges: Iterable[dict]) -> Dict[str, List[str]]:
    adj: Dict[str, List[str]] = {}
    for e in edges:
        src = str(e.get("source"))
        tgt = str(e.get("target"))
        if src not in adj:
            adj[src] = []
        adj[src].append(tgt)
    return adj


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    from math import asin, cos, radians, sin, sqrt

    r = 6371.0
    d_lat = radians(lat2 - lat1)
    d_lon = radians(lon2 - lon1)
    a = sin(d_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lon / 2) ** 2
    return 2 * r * asin(sqrt(a))


def _route_with_algorithm(
    algo: str,
    nodes: Dict[str, dict],
    adjacency: Dict[str, List[str]],
    graph: nx.DiGraph,
    src: str,
    dst: str,
) -> List[str]:
    if algo == "bfs":
        return bfs_mod.bfs_path(adjacency, src, dst)
    if algo == "dfs":
        return dfs_mod.dfs_path(adjacency, src, dst)
    if algo == "astar":
        def edge_cost(u: str, v: str) -> float:
            data = graph.get_edge_data(u, v, default={})
            length = data.get("length_km")
            if length is None:
                nu = nodes.get(u, {})
                nv = nodes.get(v, {})
                return _haversine_km(nu.get("lat", 0), nu.get("lon", 0), nv.get("lat", 0), nv.get("lon", 0))
            try:
                return float(length)
            except (TypeError, ValueError):
                return 1.0

        def heuristic(n: str, goal: str) -> float:
            nu = nodes.get(n, {})
            ng = nodes.get(goal, {})
            return _haversine_km(nu.get("lat", 0), nu.get("lon", 0), ng.get("lat", 0), ng.get("lon", 0))

        return astar_mod.astar_path(adjacency, src, dst, edge_cost=edge_cost, heuristic=heuristic)
    return _shortest_path(graph, src, dst)


def _eligible_taxis(fleet: List[dict]) -> List[Taxi]:
    taxis: List[Taxi] = []
    for v in fleet:
        state = v.get("state") or ("occupied" if v.get("occupied") else "idle")
        if state != "idle":
            continue
        autonomy = v.get("current_autonomy")
        if autonomy is None:
            autonomy = v.get("autonomy_current")
        min_autonomy = v.get("min_autonomy")
        if autonomy is not None and min_autonomy is not None and autonomy < min_autonomy:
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
    nodes: Dict[str, dict],
    adjacency: Dict[str, List[str]],
    route_algo: str,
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
        # Trajeto táxi -> pickup usa o caminho dirigido mais curto (como no matching).
        route_pickup = _shortest_path(graph, taxi.get("current"), req.get("pickup"))
        route_dropoff = _route_with_algorithm(
            route_algo, nodes, adjacency, graph, req.get("pickup"), req.get("dropoff")
        )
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
    route_algo: str,
    stop_event,
) -> None:
    nodes, edges, _ = _load_graph(graph_path)
    adjacency = _build_adjacency(edges)
    while not stop_event.is_set():
        try:
            speeds = load_traffic_speeds("data/traffic_state.json")
            graph = apply_traffic_to_graph(build_directed_graph(nodes, edges), speeds)
<<<<<<< HEAD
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
                    changed = _apply_assignments(fleet, requests, assigns, graph, nodes, adjacency, route_algo)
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
            elif algorithm == "informed_search":
                fleet = _load_fleet(fleet_state)
                requests, active_nodes = _load_requests(requests_state)
                taxis = _eligible_taxis(fleet)
                pending = _pending_requests(requests)
                if taxis and pending:
                    assigns = informed_assign_requests(
                        taxis,
                        pending,
                        nodes,
                        avg_speed_kph=avg_speed_kph,
                        graph=graph,
                    )
                    changed = _apply_assignments(fleet, requests, assigns, graph, nodes, adjacency, route_algo)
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
=======
            run_assignment_once(nodes, graph, fleet_state, requests_state, avg_speed_kph)
>>>>>>> bc07117 (Pedidos)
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

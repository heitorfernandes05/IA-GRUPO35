"""Loop que lê pedidos/frota e atribui pedidos, escrevendo rotas dirigidas."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

import networkx as nx

from src.greedy_assignment import (
    Assignment,
    Request,
    Taxi,
    apply_traffic_to_graph,
    build_directed_graph,
    greedy_assign_requests,
    load_traffic_speeds,
)
from src import astar as astar_mod
from src import bfs as bfs_mod
from src import dfs as dfs_mod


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


def _sanitize_request_assignments(fleet: List[dict], requests: List[dict]) -> bool:
    assigned_by_request = {
        v.get("request_id")
        for v in fleet
        if v.get("request_id")
    }
    changed = False
    for req in requests:
        status = req.get("status")
        if status not in ("assigned", "ongoing"):
            continue
        req_id = req.get("request_id")
        if not req_id or req_id not in assigned_by_request:
            req["status"] = "pending"
            req["assigned_to"] = None
            req["assigned_at"] = None
            req["accepted"] = False
            req["accepted_at"] = None
            req["pickup_done"] = False
            req["dropoff_done"] = False
            req["completed_at"] = None
            req["pickup_at"] = None
            req.pop("assignment_algorithm", None)
            req.pop("deadhead_km", None)
            req.pop("deadhead_time_min", None)
            changed = True
    return changed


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


def _priority_rank(priority: str) -> int:
    order = {"urgent": 0, "premium": 1, "normal": 2}
    return order.get(priority, 3)


def _edge_length_km(
    graph: nx.DiGraph,
    nodes: Dict[str, dict],
    src: str,
    dst: str,
) -> float:
    data = graph.get_edge_data(src, dst, default={})
    length = data.get("length_km")
    if length is None:
        nu = nodes.get(src, {})
        nv = nodes.get(dst, {})
        return _haversine_km(nu.get("lat", 0), nu.get("lon", 0), nv.get("lat", 0), nv.get("lon", 0))
    try:
        return float(length)
    except (TypeError, ValueError):
        return 1.0


def _edge_time_min(
    graph: nx.DiGraph,
    nodes: Dict[str, dict],
    src: str,
    dst: str,
    avg_speed_kph: float,
) -> float:
    data = graph.get_edge_data(src, dst, default={})
    travel_time = data.get("travel_time_min")
    if travel_time is not None:
        try:
            return float(travel_time)
        except (TypeError, ValueError):
            pass
    length = _edge_length_km(graph, nodes, src, dst)
    return (length / max(avg_speed_kph, 1e-3)) * 60.0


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


def _normalize_route_algo(raw: str) -> str:
    if not raw:
        return "astar"
    value = raw.strip().lower()
    if value in {"a*", "astar"}:
        return "astar"
    if value in {"bfs", "dfs"}:
        return value
    return "astar"


def _normalize_assignment_algo(raw: str) -> str:
    if not raw:
        return "greedy"
    value = raw.strip().lower()
    if value in {"astar", "a*"}:
        return "astar"
    return "greedy"


def _eligible_taxis(fleet: List[dict]) -> List[Taxi]:
    taxis: List[Taxi] = []
    for v in fleet:
        state = v.get("state") or ("assigned" if v.get("request_id") else "idle")
        if state != "idle":
            continue
        if v.get("request_id"):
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
                eco_pref=bool(req.get("eco")),
            )
        )
    return pending


def _assign_requests_astar(
    taxis: List[Taxi],
    requests: List[Request],
    nodes: Dict[str, dict],
    adjacency: Dict[str, List[str]],
    graph: nx.DiGraph,
    avg_speed_kph: float,
) -> List[Assignment]:
    current_time = time.time() * 1000.0
    available = {t.vehicle_id: t for t in taxis if not t.occupied}
    ordered_requests = sorted(
        requests,
        key=lambda r: (_priority_rank(r.priority), -(r.created_at_ms or current_time)),
    )
    decisions: List[Assignment] = []

    for req in ordered_requests:
        best_vehicle_id = None
        best_eta = None
        best_deadhead_km = None
        pickup_id = str(req.pickup_id)
        for vid, taxi in list(available.items()):
            if taxi.location_id is None:
                continue
            if taxi.capacity is not None and req.passengers > taxi.capacity:
                continue
            if req.eco_pref and not taxi.vehicle_type.lower().startswith("el"):
                continue
            start = str(taxi.location_id)

            def edge_cost(u: str, v: str) -> float:
                return _edge_time_min(graph, nodes, u, v, avg_speed_kph)

            def heuristic(n: str, goal: str) -> float:
                nu = nodes.get(n, {})
                ng = nodes.get(goal, {})
                dist_km = _haversine_km(
                    nu.get("lat", 0),
                    nu.get("lon", 0),
                    ng.get("lat", 0),
                    ng.get("lon", 0),
                )
                return (dist_km / max(avg_speed_kph, 1e-3)) * 60.0

            path = astar_mod.astar_path(
                adjacency,
                start,
                pickup_id,
                edge_cost=edge_cost,
                heuristic=heuristic,
            )
            if not path:
                continue
            eta_min = 0.0
            deadhead_km = 0.0
            for u, v in zip(path, path[1:]):
                eta_min += _edge_time_min(graph, nodes, u, v, avg_speed_kph)
                deadhead_km += _edge_length_km(graph, nodes, u, v)
            if best_eta is None or eta_min < best_eta:
                best_vehicle_id = vid
                best_eta = eta_min
                best_deadhead_km = deadhead_km

        if best_vehicle_id:
            decisions.append(
                Assignment(
                    vehicle_id=best_vehicle_id,
                    request_id=req.request_id,
                    score=best_eta or 0.0,
                    eta_min=best_eta or 0.0,
                    deadhead_km=best_deadhead_km or 0.0,
                    trip_km=0.0,
                )
            )
            available.pop(best_vehicle_id, None)

    return decisions


def _apply_assignment(
    taxi: dict,
    req: dict,
    route_pickup: List[str],
    route_dropoff: List[str],
    assignment_algo: str,
    deadhead_km: float,
    deadhead_min: float,
) -> None:
    taxi["request_id"] = req.get("request_id")
    taxi["state"] = "assigned"
    taxi["route_phase"] = "pickup"
    taxi["route"] = route_pickup
    taxi["route_to_pickup"] = route_pickup
    taxi["route_to_dropoff"] = route_dropoff
    taxi["route_index"] = 0
    taxi["progress"] = 0.0
    taxi["target"] = route_pickup[1]
    req["status"] = "assigned"
    req["assigned_to"] = taxi.get("id") or taxi.get("vehicle_id")
    req["assigned_at"] = int(time.time() * 1000)
    req["assignment_algorithm"] = assignment_algo
    req["deadhead_km"] = deadhead_km
    req["deadhead_time_min"] = deadhead_min


def _apply_assignments(
    fleet: List[dict],
    requests: List[dict],
    nodes: Dict[str, dict],
    adjacency: Dict[str, List[str]],
    graph: nx.DiGraph,
    assignments,
    route_algo: str,
    assignment_algo: str,
    avg_speed_kph: float,
) -> bool:
    route_algo = _normalize_route_algo(route_algo)
    fleet_by_id = {v.get("id") or v.get("vehicle_id"): v for v in fleet}
    request_by_id = {r.get("request_id"): r for r in requests}
    changed = False
    for a in assignments:
        taxi = fleet_by_id.get(a.vehicle_id)
        req = request_by_id.get(a.request_id)
        if not taxi or not req:
            continue
        if taxi.get("request_id"):
            continue
        pickup = req.get("pickup")
        dropoff = req.get("dropoff")
        if pickup is None or dropoff is None:
            continue
        req_route = req.get("route_to_dropoff")
        if not isinstance(req_route, list) or len(req_route) < 2:
            continue
        route_dropoff = [str(n) for n in req_route]
        if route_dropoff[0] != str(pickup) or route_dropoff[-1] != str(dropoff):
            continue
        route_pickup = _shortest_path(graph, taxi.get("current"), pickup)
        if len(route_pickup) < 2:
            continue
        deadhead_km = 0.0
        deadhead_min = 0.0
        for u, v in zip(route_pickup, route_pickup[1:]):
            deadhead_km += _edge_length_km(graph, nodes, u, v)
            deadhead_min += _edge_time_min(graph, nodes, u, v, avg_speed_kph)
        _apply_assignment(
            taxi,
            req,
            route_pickup,
            route_dropoff,
            assignment_algo,
            deadhead_km,
            deadhead_min,
        )
        changed = True
    return changed


def run_assignment_once(
    nodes: Dict[str, dict],
    adjacency: Dict[str, List[str]],
    graph: nx.DiGraph,
    fleet_path: Path,
    requests_path: Path,
    avg_speed_kph: float,
    algorithm: str,
    route_algo: str,
) -> bool:
    """Single pass: load states, assign, and persist."""
    fleet = _load_fleet(fleet_path)
    requests, active_nodes = _load_requests(requests_path)
    sanitized = _sanitize_request_assignments(fleet, requests)
    taxis = _eligible_taxis(fleet)
    pending = _pending_requests(requests)
    changed = False
    if taxis and pending:
        algo = _normalize_assignment_algo(algorithm)
        if algo == "astar":
            assignments = _assign_requests_astar(
                taxis, pending, nodes, adjacency, graph, avg_speed_kph
            )
        else:
            assignments = greedy_assign_requests(
                taxis, pending, nodes, avg_speed_kph=avg_speed_kph, graph=graph
            )
        changed = _apply_assignments(
            fleet,
            requests,
            nodes,
            adjacency,
            graph,
            assignments,
            route_algo,
            algo,
            avg_speed_kph,
        )

    if not (changed or sanitized):
        return False

    now = int(time.time() * 1000)
    for vehicle in fleet:
        vehicle.pop("occupied", None)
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
            run_assignment_once(
                nodes,
                adjacency,
                graph,
                fleet_state,
                requests_state,
                avg_speed_kph,
                algorithm,
                route_algo,
            )
        except Exception:
            # ignore and keep trying
            pass
        stop_event.wait(interval)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Loop de atribuição (greedy/astar) escrevendo estados para o dashboard."
    )
    parser.add_argument("--graph", type=Path, default=Path("data/filtered_graph.json"))
    parser.add_argument("--fleet-state", type=Path, default=Path("data/fleet_state.json"))
    parser.add_argument(
        "--requests-state", type=Path, default=Path("data/requests_state.json")
    )
    parser.add_argument("--avg-speed", type=float, default=28.0)
    parser.add_argument("--interval", type=float, default=1.5, help="Segundos entre iterações.")
    parser.add_argument("--once", action="store_true", help="Corre apenas uma iteração.")
    parser.add_argument(
        "--algorithm",
        choices=["greedy", "astar"],
        default="greedy",
        help="Estratégia de atribuição (taxi -> pedido).",
    )
    args = parser.parse_args()

    nodes, edges, _ = _load_graph(args.graph)
    adjacency = _build_adjacency(edges)
    route_algo = "astar"
    assignment_algo = args.algorithm

    while True:
        try:
            speeds = load_traffic_speeds("data/traffic_state.json")
            graph = apply_traffic_to_graph(build_directed_graph(nodes, edges), speeds)
            run_assignment_once(
                nodes,
                adjacency,
                graph,
                args.fleet_state,
                args.requests_state,
                args.avg_speed,
                assignment_algo,
                route_algo,
            )
        except OSError:
            time.sleep(args.interval)
            continue

        if args.once:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()

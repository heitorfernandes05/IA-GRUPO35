"""Greedy matching between taxi requests and available vehicles.

The algorithm iterates the pending requests in priority order and picks, for each
one, the available taxi with the lowest composite score. The score favours:
- shorter deadheading distance to the pick-up point
- respecting customer preferences (maximum wait time and eco preference)
- giving precedence to urgent or premium requests
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import networkx as nx

# --------------------------------------------------------------------------- #
# Data models                                                                 #
# --------------------------------------------------------------------------- #


@dataclass
class Taxi:
    vehicle_id: str
    location_id: str
    vehicle_type: str = "desconhecido"  # e.g. "elétrico" or "combustão"
    capacity: Optional[int] = None
    autonomy_km: Optional[float] = None
    occupied: bool = False


@dataclass
class Request:
    request_id: str
    pickup_id: str
    dropoff_id: str
    passengers: int = 1
    priority: str = "normal"  # "urgent" | "premium" | "normal"
    created_at_ms: Optional[float] = None
    max_wait_min: Optional[float] = None
    eco_pref: bool = False  # True means prefer vehicles with menor pegada ecológica


@dataclass
class Assignment:
    vehicle_id: str
    request_id: str
    score: float
    eta_min: float
    deadhead_km: float
    trip_km: float


# --------------------------------------------------------------------------- #
# Helpers                                                                     #
# --------------------------------------------------------------------------- #


def _haversine_km(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    lat1, lon1 = a
    lat2, lon2 = b
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    lat1 = math.radians(lat1)
    lat2 = math.radians(lat2)
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def _coords(nodes: Dict[str, dict], node_id: str) -> Optional[Tuple[float, float]]:
    node = nodes.get(str(node_id))
    if not node:
        return None
    lat = node.get("lat") or node.get("y")
    lon = node.get("lon") or node.get("x")
    if lat is None or lon is None:
        return None
    try:
        return float(lat), float(lon)
    except (TypeError, ValueError):
        return None


def _distance_km(nodes: Dict[str, dict], src: str, dst: str) -> Optional[float]:
    a = _coords(nodes, src)
    b = _coords(nodes, dst)
    if a is None or b is None:
        return None
    return _haversine_km(a, b)


def build_directed_graph(nodes: Dict[str, dict], edges: Iterable[dict]) -> nx.DiGraph:
    """Build a directed graph with length weights; tolerates missing fields."""
    g = nx.DiGraph()
    for nid in nodes:
        g.add_node(str(nid))
    for edge in edges:
        src = str(edge.get("source"))
        tgt = str(edge.get("target"))
        if src not in nodes or tgt not in nodes:
            continue
        length = edge.get("length_km")
        if length is None and edge.get("length") is not None:
            try:
                length = float(edge["length"]) / 1000.0
            except (TypeError, ValueError):
                length = None
        if length is None:
            length = _distance_km(nodes, src, tgt)
        speed = edge.get("speed_kph") or edge.get("speed_km/h") or edge.get("speed")
        travel_min = None
        try:
            length_val = float(length)
        except (TypeError, ValueError):
            length_val = None
        if length_val is not None and speed:
            try:
                speed_val = float(speed)
                if speed_val > 0:
                    travel_min = (length_val / speed_val) * 60.0
            except (TypeError, ValueError):
                travel_min = None
        try:
            g.add_edge(src, tgt, length_km=float(length), travel_time_min=travel_min)
        except (TypeError, ValueError):
            continue
    return g


def apply_traffic_to_graph(graph: nx.DiGraph, traffic: Dict[str, float]) -> nx.DiGraph:
    """Update edge travel_time_min using a traffic speed map (key: 'u->v')."""
    if not traffic:
        return graph
    for u, v, data in graph.edges(data=True):
        key = f"{u}->{v}"
        speed = traffic.get(key)
        length = data.get("length_km")
        if speed is None or length is None:
            continue
        try:
            speed_val = float(speed)
            length_val = float(length)
            if speed_val > 0:
                data["travel_time_min"] = (length_val / speed_val) * 60.0
        except (TypeError, ValueError):
            continue
    return graph


def load_traffic_speeds(path: str | Path) -> Dict[str, float]:
    """Load speed_kph per edge from a traffic JSON (built by traffic_simulation)."""
    p = Path(path)
    if not p.exists():
        return {}
    try:
        import json

        data = json.loads(p.read_text())
        speeds = {}
        for edge in data.get("edges", []):
            key = edge.get("key") or f"{edge.get('source')}->{edge.get('target')}"
            if not key:
                continue
            speed = edge.get("speed_kph")
            try:
                speeds[key] = float(speed)
            except (TypeError, ValueError):
                continue
        return speeds
    except Exception:
        return {}


def _shortest_path_km(
    graph: Optional[nx.DiGraph],
    nodes: Dict[str, dict],
    src: str,
    dst: str,
    *,
    weight: str = "length_km",
) -> Optional[float]:
    if graph is None:
        return _distance_km(nodes, src, dst)

    @lru_cache(maxsize=4096)
    def _cached(u: str, v: str, w: str) -> Optional[float]:
        try:
            return nx.shortest_path_length(graph, u, v, weight=w)
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return None

    return _cached(str(src), str(dst), weight)


def _priority_rank(priority: str) -> int:
    order = {"urgent": 0, "premium": 1, "normal": 2}
    return order.get(priority, 3)


# --------------------------------------------------------------------------- #
# Greedy assignment logic                                                     #
# --------------------------------------------------------------------------- #


def _score_pair(
    taxi: Taxi,
    request: Request,
    nodes: Dict[str, dict],
    now_ms: float,
    avg_speed_kph: float,
    graph: Optional[nx.DiGraph],
) -> Optional[Assignment]:
    to_pickup = _shortest_path_km(graph, nodes, taxi.location_id, request.pickup_id, weight="length_km")
    pickup_to_drop = _shortest_path_km(graph, nodes, request.pickup_id, request.dropoff_id, weight="length_km")
    to_pickup_time = _shortest_path_km(graph, nodes, taxi.location_id, request.pickup_id, weight="travel_time_min")
    pickup_to_drop_time = _shortest_path_km(graph, nodes, request.pickup_id, request.dropoff_id, weight="travel_time_min")
    if to_pickup is None or pickup_to_drop is None:
        return None

    deadhead_km = to_pickup
    trip_km = pickup_to_drop
    total_km = deadhead_km + trip_km

    if taxi.autonomy_km is not None and total_km > taxi.autonomy_km:
        return None
    if taxi.capacity is not None and request.passengers > taxi.capacity:
        return None
    if taxi.occupied:
        return None
    if request.eco_pref and not taxi.vehicle_type.lower().startswith("el"):
        return None

    if to_pickup_time is not None:
        eta_min = to_pickup_time
    else:
        eta_min = (deadhead_km / max(avg_speed_kph, 1e-3)) * 60.0
    waited_min = 0.0
    if request.created_at_ms is not None:
        waited_min = max(0.0, (now_ms - request.created_at_ms) / 60000.0)
    if request.max_wait_min is not None and eta_min + waited_min > request.max_wait_min:
        return None

    score = 0.0

    # Penalise quilómetros sem passageiro mais do que a viagem com passageiro.
    deadhead_cost = to_pickup_time if to_pickup_time is not None else deadhead_km
    trip_cost = pickup_to_drop_time if pickup_to_drop_time is not None else trip_km
    score += deadhead_cost * 1.2
    score += trip_cost * 0.5

    # Pedido mais urgente/premium recebe bónus (score menor é melhor).
    priority_bonus = {0: 3.0, 1: 1.5}.get(_priority_rank(request.priority), 0.0)
    score -= priority_bonus

    # Respeito por preferência ambiental.
    if request.eco_pref:
        if taxi.vehicle_type.lower().startswith("el"):
            score -= 1.0
        else:
            score += 1.0

    # Penalizar aproximação ao limite de espera do cliente.
    if request.max_wait_min is not None:
        slack = request.max_wait_min - (eta_min + waited_min)
        if slack < 5:
            score += (5 - max(slack, 0)) * 0.4
    else:
        score += eta_min * 0.02

    return Assignment(
        vehicle_id=taxi.vehicle_id,
        request_id=request.request_id,
        score=score,
        eta_min=eta_min,
        deadhead_km=deadhead_km,
        trip_km=trip_km,
    )


def greedy_assign_requests(
    taxis: Iterable[Taxi],
    requests: Iterable[Request],
    nodes: Dict[str, dict],
    *,
    now_ms: Optional[float] = None,
    avg_speed_kph: float = 28.0,
    graph: Optional[nx.DiGraph] = None,
) -> List[Assignment]:
    """Return greedy vehicle→pedido assignments ordered by decision step.

    Args:
        taxis: Iterable de estados de veículos disponíveis.
        requests: Pedidos ativos a tratar.
        nodes: Dicionário de nós do grafo com chaves `lat` e `lon`.
        now_ms: Epoch em ms usado para calcular tempos de espera (por defeito, now()).
        avg_speed_kph: Velocidade média usada para estimar ETA até ao pick-up.
        graph: Grafo dirigido opcional com pesos em km (respeita sentido das vias).
    """
    current_time = now_ms if now_ms is not None else time.time() * 1000.0
    available = {t.vehicle_id: t for t in taxis if not t.occupied}
    ordered_requests = sorted(
        requests,
        key=lambda r: (_priority_rank(r.priority), -(r.created_at_ms or current_time)),
    )

    decisions: List[Assignment] = []
    for req in ordered_requests:
        best: Optional[Assignment] = None
        best_vehicle_id: Optional[str] = None
        for vid, taxi in list(available.items()):
            candidate = _score_pair(taxi, req, nodes, current_time, avg_speed_kph, graph)
            if candidate is None:
                continue
            if best is None or candidate.score < best.score:
                best = candidate
                best_vehicle_id = vid
        if best is not None and best_vehicle_id is not None:
            decisions.append(best)
            available.pop(best_vehicle_id, None)
    return decisions


__all__ = ["Taxi", "Request", "Assignment", "greedy_assign_requests", "build_directed_graph", "apply_traffic_to_graph", "load_traffic_speeds"]

from __future__ import annotations

import heapq
import math
from typing import Callable, Dict, List, Optional, Tuple

EdgeCostFn = Callable[[str, str], float]
HeuristicFn = Callable[[str, str], float]
DEFAULT_SPEED_KPH = 30.0


def _reconstruct_path(
    parents: Dict[str, Optional[str]],
    start: str,
    goal: str,
) -> List[str]:
    if goal not in parents:
        return []
    path = [goal]
    current = goal
    while current != start:
        current = parents.get(current)
        if current is None:
            return []
        path.append(current)
    path.reverse()
    return path


def astar_path(
    adjacency: Dict[str, List[str]],
    start: str,
    goal: str,
    *,
    edge_cost: EdgeCostFn | None = None,
    heuristic: HeuristicFn | None = None,
) -> List[str]:
    if start == goal:
        return [start]

    if edge_cost is None:
        edge_cost = lambda _src, _dst: 1.0
    if heuristic is None:
        heuristic = lambda _node, _goal: 0.0

    open_heap: List[Tuple[float, int, str]] = []
    g_score: Dict[str, float] = {start: 0.0}
    parents: Dict[str, Optional[str]] = {start: None}
    counter = 0

    heapq.heappush(open_heap, (heuristic(start, goal), counter, start))
    closed = set()

    while open_heap:
        _, _, current = heapq.heappop(open_heap)
        if current in closed:
            continue
        if current == goal:
            return _reconstruct_path(parents, start, goal)
        closed.add(current)

        for neighbor in adjacency.get(current, []):
            if neighbor in closed:
                continue
            tentative_g = g_score[current] + edge_cost(current, neighbor)
            if tentative_g < g_score.get(neighbor, float("inf")):
                parents[neighbor] = current
                g_score[neighbor] = tentative_g
                counter += 1
                f_score = tentative_g + heuristic(neighbor, goal)
                heapq.heappush(open_heap, (f_score, counter, neighbor))

    return []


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


def make_edge_cost(
    *,
    edge_time_min: Dict[Tuple[str, str], float],
    edge_length_km: Dict[Tuple[str, str], float],
    edge_speed_kph: Dict[Tuple[str, str], float],
    cost_per_km: float,
    default_speed_kph: float = DEFAULT_SPEED_KPH,
) -> EdgeCostFn:
    def _edge_cost(src: str, dst: str) -> float:
        key = (src, dst)
        length_km = edge_length_km.get(key)
        time_min = _edge_time_min(
            key,
            edge_time_min=edge_time_min,
            edge_length_km=edge_length_km,
            edge_speed_kph=edge_speed_kph,
            default_speed_kph=default_speed_kph,
        )
        distance_cost = (length_km * cost_per_km) if length_km is not None else 0.0
        return (time_min or 0.0) + distance_cost

    return _edge_cost


def make_heuristic(
    *,
    nodes: Dict[str, dict],
    adjacency: Dict[str, List[str]],
    edge_time_min: Dict[Tuple[str, str], float],
    edge_length_km: Dict[Tuple[str, str], float],
    edge_speed_kph: Dict[Tuple[str, str], float],
    cost_per_km: float,
    default_speed_kph: float = DEFAULT_SPEED_KPH,
) -> HeuristicFn:
    def _min_next_edge_time(node_id: str) -> float:
        best: Optional[float] = None
        for neighbor in adjacency.get(node_id, []):
            key = (node_id, neighbor)
            time_min = _edge_time_min(
                key,
                edge_time_min=edge_time_min,
                edge_length_km=edge_length_km,
                edge_speed_kph=edge_speed_kph,
                default_speed_kph=default_speed_kph,
            )
            if time_min is None:
                continue
            if best is None or time_min < best:
                best = time_min
        return best or 0.0

    def _heuristic(node_id: str, goal_id: str) -> float:
        src = nodes.get(node_id)
        dst = nodes.get(goal_id)
        if not src or not dst:
            return 0.0
        dist_km = _haversine_km((src["lat"], src["lon"]), (dst["lat"], dst["lon"]))
        return (dist_km * cost_per_km) + _min_next_edge_time(node_id)

    return _heuristic

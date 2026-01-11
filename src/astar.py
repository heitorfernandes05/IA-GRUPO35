from __future__ import annotations

import heapq
from typing import Callable, Dict, List, Optional, Tuple

EdgeCostFn = Callable[[str, str], float]
HeuristicFn = Callable[[str, str], float]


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

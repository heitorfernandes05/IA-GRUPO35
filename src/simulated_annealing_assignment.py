"""Simulated annealing assignment (puro, independente do greedy)."""

from __future__ import annotations

import math
import random
import time
from typing import Dict, Iterable, List, Optional, Tuple

import networkx as nx

from src.greedy_assignment import (
    Assignment,
    Request,
    Taxi,
    _score_pair,  # internal scorer reused
)


def simulated_annealing_assign_requests(
    taxis: Iterable[Taxi],
    requests: Iterable[Request],
    nodes: Dict[str, dict],
    *,
    now_ms: Optional[float] = None,
    avg_speed_kph: float = 28.0,
    graph: Optional[nx.DiGraph] = None,
    max_iters: int = 300,
    start_temp: Optional[float] = None,
    cooling: float = 0.95,
    seed: Optional[int] = None,
) -> List[Assignment]:
    """Simulated annealing: começa aleatório e aceita piores soluções com probabilidade exp(-Δ/T)."""
    current_time = now_ms if now_ms is not None else time.time() * 1000.0
    rng = random.Random(seed)
    taxis_list = [t for t in taxis if not t.occupied]
    reqs_list = list(requests)
    if not taxis_list or not reqs_list:
        return []

    score_map: Dict[Tuple[str, str], Assignment] = {}
    for t in taxis_list:
        for r in reqs_list:
            cand = _score_pair(t, r, nodes, current_time, avg_speed_kph, graph)
            if cand:
                score_map[(t.vehicle_id, r.request_id)] = cand

    rng.shuffle(taxis_list)
    rng.shuffle(reqs_list)
    assign_map: Dict[str, Assignment] = {}
    for r in reqs_list:
        feasible = [
            score_map[(t.vehicle_id, r.request_id)]
            for t in taxis_list
            if (t.vehicle_id, r.request_id) in score_map and t.vehicle_id not in assign_map
        ]
        if not feasible:
            continue
        pick = rng.choice(feasible)
        assign_map[pick.vehicle_id] = pick

    def total_cost(assigns: Dict[str, Assignment]) -> float:
        return sum(a.score for a in assigns.values())

    def propose_swap(assigns: Dict[str, Assignment]) -> Optional[Dict[str, Assignment]]:
        vids = list(assigns.keys())
        if len(vids) < 2:
            return None
        v1, v2 = rng.sample(vids, 2)
        a1, a2 = assigns[v1], assigns[v2]
        cand1 = score_map.get((v1, a2.request_id))
        cand2 = score_map.get((v2, a1.request_id))
        if not cand1 or not cand2:
            return None
        new_assigns = dict(assigns)
        new_assigns[v1] = cand1
        new_assigns[v2] = cand2
        return new_assigns

    current = assign_map
    best = dict(current)
    current_cost = total_cost(current)
    best_cost = current_cost
    temp = start_temp or (abs(current_cost) + 1.0)

    for _ in range(max_iters):
        candidate = propose_swap(current)
        if not candidate:
            temp *= cooling
            continue
        cand_cost = total_cost(candidate)
        delta = cand_cost - current_cost
        if delta < 0 or rng.random() < math.exp(-delta / max(temp, 1e-6)):
            current = candidate
            current_cost = cand_cost
            if cand_cost < best_cost:
                best = candidate
                best_cost = cand_cost
        temp *= cooling
        if temp < 1e-3:
            break

    return list(best.values())


__all__ = ["simulated_annealing_assign_requests"]

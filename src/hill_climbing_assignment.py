"""Hill climbing assignment (independente do greedy)."""

from __future__ import annotations

import random
import time
from typing import Dict, Iterable, List, Optional, Tuple

import networkx as nx

from src.greedy_assignment import (
    Assignment,
    Request,
    Taxi,
    apply_traffic_to_graph,
    build_directed_graph,
    load_traffic_speeds,
    _score_pair,  # internal helper reused for scoring
)


def hill_climb_assign_requests(
    taxis: Iterable[Taxi],
    requests: Iterable[Request],
    nodes: Dict[str, dict],
    *,
    now_ms: Optional[float] = None,
    avg_speed_kph: float = 28.0,
    graph: Optional[nx.DiGraph] = None,
    max_iters: int = 100,
    seed: Optional[int] = None,
) -> List[Assignment]:
    """Hill climbing puro: arranca com atribuição aleatória e faz melhorias locais."""
    current_time = now_ms if now_ms is not None else time.time() * 1000.0
    rng = random.Random(seed)
    taxis_list = [t for t in taxis if not t.occupied]
    reqs_list = list(requests)
    if not taxis_list or not reqs_list:
        return []

    # Pré-calcula scores viáveis
    score_map: Dict[Tuple[str, str], Assignment] = {}
    for t in taxis_list:
        for r in reqs_list:
            cand = _score_pair(t, r, nodes, current_time, avg_speed_kph, graph)
            if cand:
                score_map[(t.vehicle_id, r.request_id)] = cand

    # Estado inicial aleatório (sem greedy)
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

    best_cost = total_cost(assign_map)

    def try_swap(assigns: Dict[str, Assignment], vid1: str, vid2: str) -> Optional[Dict[str, Assignment]]:
        a1 = assigns.get(vid1)
        a2 = assigns.get(vid2)
        if not a1 or not a2:
            return None
        cand1 = score_map.get((vid1, a2.request_id))
        cand2 = score_map.get((vid2, a1.request_id))
        if not cand1 or not cand2:
            return None
        new_assigns = dict(assigns)
        new_assigns[vid1] = cand1
        new_assigns[vid2] = cand2
        return new_assigns

    def try_fill(assigns: Dict[str, Assignment]) -> Dict[str, Assignment]:
        assigned_reqs = {a.request_id for a in assigns.values()}
        assigned_taxis = set(assigns.keys())
        free_taxis = [t for t in taxis_list if t.vehicle_id not in assigned_taxis]
        pending = [r for r in reqs_list if r.request_id not in assigned_reqs]
        best = assigns
        best_score = total_cost(assigns)
        for t in free_taxis:
            for r in pending:
                cand = score_map.get((t.vehicle_id, r.request_id))
                if not cand:
                    continue
                new_assigns = dict(assigns)
                new_assigns[t.vehicle_id] = cand
                cost = total_cost(new_assigns)
                if cost < best_score:
                    best = new_assigns
                    best_score = cost
        return best

    iters = 0
    improved = True
    while improved and iters < max_iters:
        improved = False
        iters += 1
        vids = list(assign_map.keys())
        for i in range(len(vids)):
            for j in range(i + 1, len(vids)):
                alt = try_swap(assign_map, vids[i], vids[j])
                if not alt:
                    continue
                cost = total_cost(alt)
                if cost + 1e-6 < best_cost:
                    assign_map = alt
                    best_cost = cost
                    improved = True
        filled = try_fill(assign_map)
        filled_cost = total_cost(filled)
        if filled_cost + 1e-6 < best_cost:
            assign_map = filled
            best_cost = filled_cost
            improved = True

    return list(assign_map.values())


__all__ = ["hill_climb_assign_requests", "apply_traffic_to_graph", "build_directed_graph", "load_traffic_speeds", "Taxi", "Request", "Assignment"]

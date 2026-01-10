"""Informed search assignment (wrapper using heuristic score)."""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional

import networkx as nx

from src.greedy_assignment import Assignment, Request, Taxi, greedy_assign_requests


def informed_assign_requests(
    taxis: Iterable[Taxi],
    requests: Iterable[Request],
    nodes: Dict[str, dict],
    *,
    now_ms: Optional[float] = None,
    avg_speed_kph: float = 28.0,
    graph: Optional[nx.DiGraph] = None,
) -> List[Assignment]:
    """Informed (best-first) assignment using the same heuristic score as o greedy."""
    return greedy_assign_requests(
        taxis, requests, nodes, now_ms=now_ms, avg_speed_kph=avg_speed_kph, graph=graph
    )


__all__ = ["informed_assign_requests"]

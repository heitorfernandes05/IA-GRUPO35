from __future__ import annotations

from collections import deque
from typing import Dict, List, Optional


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


def bfs_path(
    adjacency: Dict[str, List[str]],
    start: str,
    goal: str,
) -> List[str]:
    if start == goal:
        return [start]

    visited = {start}
    parents: Dict[str, Optional[str]] = {start: None}
    queue: deque[str] = deque([start])

    while queue:
        node = queue.popleft()
        for neighbor in adjacency.get(node, []):
            if neighbor in visited:
                continue
            visited.add(neighbor)
            parents[neighbor] = node
            if neighbor == goal:
                return _reconstruct_path(parents, start, goal)
            queue.append(neighbor)

    return []

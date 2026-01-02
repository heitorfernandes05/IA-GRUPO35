from __future__ import annotations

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


def dfs_path(
    adjacency: Dict[str, List[str]],
    start: str,
    goal: str,
) -> List[str]:
    if start == goal:
        return [start]

    visited = set()
    parents: Dict[str, Optional[str]] = {start: None}
    stack: List[str] = [start]

    while stack:
        node = stack.pop()
        if node in visited:
            continue
        visited.add(node)
        if node == goal:
            return _reconstruct_path(parents, start, goal)
        for neighbor in reversed(adjacency.get(node, [])):
            if neighbor not in visited:
                if neighbor not in parents:
                    parents[neighbor] = node
                stack.append(neighbor)

    return []

"""Shared fleet utilities for the live dashboard."""
from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Dict, List, Optional


def load_fleet(path: Optional[str]) -> List[dict]:
    if not path:
        return []
    p = Path(path)
    if not p.exists():
        return []
    data = json.loads(p.read_text())
    if isinstance(data, dict) and "vehicles" in data:
        return data["vehicles"]
    if isinstance(data, list):
        return data
    return []


def choose_next(
    current: str,
    previous: Optional[str],
    adjacency: Dict[str, List[str]],
    rng: random.Random,
) -> Optional[str]:
    neighbors = adjacency.get(current, [])
    if not neighbors:
        return None
    options = [n for n in neighbors if n != previous] or neighbors
    return rng.choice(options)

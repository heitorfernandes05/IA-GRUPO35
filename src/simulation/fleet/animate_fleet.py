"""Shared fleet utilities for the live dashboard."""
from __future__ import annotations

import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional


@dataclass
class VehicleState:
    vehicle_id: str
    vehicle_type: str
    capacity: int | None
    autonomy_max: float | None
    min_autonomy: float | None
    initial_autonomy: float | None
    base_consumption: float | None
    consumption_cost: float | None
    current: str
    target: Optional[str]
    previous: Optional[str]
    progress: float
    speed: float
    lon: float
    lat: float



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


def create_vehicle(
    vid: str,
    start: str,
    vtype: str,
    capacity: int | None,
    autonomy_max: float | None,
    min_autonomy: float | None,
    initial_autonomy: float | None,
    base_consumption: float | None,
    consumption_cost: float | None,
    adjacency: Dict[str, List[str]],
    nodes: Dict[str, dict],
    rng: random.Random,
) -> VehicleState:
    if start not in nodes:
        start = rng.choice(list(nodes.keys()))

    target = choose_next(start, None, adjacency, rng)

    progress = rng.uniform(0.0, 0.4)
    speed = rng.uniform(0.2, 0.6)

    base = nodes[start]
    lon, lat = base["lon"], base["lat"]

    if target in nodes:
        dst = nodes[target]
        lon += (dst["lon"] - lon) * progress
        lat += (dst["lat"] - lat) * progress

    return VehicleState(
        vehicle_id=vid,
        vehicle_type=vtype,
        capacity=capacity,
        autonomy_max=autonomy_max,
        min_autonomy=min_autonomy,
        initial_autonomy=initial_autonomy,
        base_consumption=base_consumption,
        consumption_cost=consumption_cost,
        current=start,
        target=target,
        previous=None,
        progress=progress,
        speed=speed,
        lon=lon,
        lat=lat,
    )

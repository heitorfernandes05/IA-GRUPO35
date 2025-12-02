"""
Alternative loader for the Braga road network using the `overpy` library.

Motivation: the OSMnx workflow occasionally fails (pyproj issues, heavy graphs),
so this script uses Overpass directly via `overpy` and builds a lighter graph
centered on Avenida da Liberdade. The JSON output matches the format consumed
by `graph_builder` and the visualization utilities.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from math import asin, cos, radians, sin, sqrt
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

import overpy

from src.osm_braga_loader import (
    DEFAULT_CENTER,
    DEFAULT_HIGHWAY_TYPES,
    DEFAULT_MAX_NODES,
    _cap_graph_data,
)


@dataclass
class EdgeRecord:
    source: str
    target: str
    length_km: float
    travel_time_min: float | None
    highway: str | None


def _estimate_speed(highway: str | None) -> float:
    speeds = {
        "motorway": 90,
        "motorway_link": 70,
        "trunk": 80,
        "trunk_link": 60,
        "primary": 70,
        "primary_link": 60,
        "secondary": 60,
        "secondary_link": 50,
        "tertiary": 50,
        "tertiary_link": 40,
    }
    return speeds.get(highway, 40)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6371.0
    d_lat = radians(lat2 - lat1)
    d_lon = radians(lat2 - lon1)
    a = sin(d_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lon / 2) ** 2
    c = 2 * asin(sqrt(a))
    return R * c


def download_braga_overpy(
    center: Tuple[float, float] = DEFAULT_CENTER,
    radius_km: float = 5.0,
    highway_types: Tuple[str, ...] | None = DEFAULT_HIGHWAY_TYPES,
) -> Dict[str, Any]:
    lat, lon = center
    radius_m = radius_km * 1000
    highway_pattern = "|".join(highway_types) if highway_types else ".+"

    query = f"""
    [out:json][timeout:180];
    (
      way["highway"~"^({highway_pattern})$"](around:{int(radius_m)},{lat},{lon});
    );
    (._;>;);
    out body;
    """

    api = overpy.Overpass()
    result = api.query(query)

    nodes: Dict[str, Dict[str, float]] = {}
    for node in result.nodes:
        nodes[node.id] = {"id": str(node.id), "lat": float(node.lat), "lon": float(node.lon)}

    edges: List[EdgeRecord] = []
    for way in result.ways:
        highway = way.tags.get("highway")
        if highway_types and highway not in highway_types:
            continue
        if len(way.nodes) < 2:
            continue

        for u, v in zip(way.nodes, way.nodes[1:]):
            if str(u.id) not in nodes or str(v.id) not in nodes:
                continue
            length_km = _haversine_km(u.lat, u.lon, v.lat, v.lon)
            speed = _estimate_speed(highway)
            travel_time = (length_km / speed) * 60 if speed else None
            edges.append(
                EdgeRecord(
                    source=str(u.id),
                    target=str(v.id),
                    length_km=length_km,
                    travel_time_min=travel_time,
                    highway=highway,
                )
            )
            if way.tags.get("oneway") != "yes":
                edges.append(
                    EdgeRecord(
                        source=str(v.id),
                        target=str(u.id),
                        length_km=length_km,
                        travel_time_min=travel_time,
                        highway=highway,
                    )
                )

    payload = {
        "nodes": list(nodes.values()),
        "edges": [asdict(edge) for edge in edges],
        "metadata": {
            "source": "overpy",
            "center": center,
            "radius_km": radius_km,
            "highway_filter": highway_types,
        },
    }
    return payload


def save_payload(
    payload: Dict[str, Any],
    output_path: str | Path = "data/map_data.json",
    *,
    max_nodes: int | None = DEFAULT_MAX_NODES,
) -> Path:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    capped = _cap_graph_data(payload, center=tuple(payload["metadata"]["center"]), max_nodes=max_nodes)
    output_path.write_text(json.dumps(capped, indent=2))
    return output_path


def export_overpy_graph(
    output_path: str | Path = "data/map_data.json",
    *,
    center: Tuple[float, float] = DEFAULT_CENTER,
    radius_km: float = 5.0,
    highway_types: Tuple[str, ...] | None = DEFAULT_HIGHWAY_TYPES,
    max_nodes: int | None = DEFAULT_MAX_NODES,
) -> Path:
    payload = download_braga_overpy(center=center, radius_km=radius_km, highway_types=highway_types)
    return save_payload(payload, output_path=output_path, max_nodes=max_nodes)


if __name__ == "__main__":  # pragma: no cover - CLI helper
    import argparse

    parser = argparse.ArgumentParser(description="Download Braga graph via overpy")
    parser.add_argument("--radius", type=float, default=5.0)
    parser.add_argument("--output", type=Path, default=Path("data/map_data.json"))
    parser.add_argument("--max-nodes", type=int, default=DEFAULT_MAX_NODES)
    parser.add_argument(
        "--highways",
        type=str,
        default=",".join(DEFAULT_HIGHWAY_TYPES),
        help="Comma-separated highway tags to keep",
    )
    args = parser.parse_args()

    highways = tuple(h.strip() for h in args.highways.split(",") if h.strip())
    print(f"Downloading Braga graph via overpy (radius {args.radius} km)...")
    path = export_overpy_graph(
        output_path=args.output,
        radius_km=args.radius,
        highway_types=highways or None,
        max_nodes=args.max_nodes,
    )
    print(f"Graph saved to {path}")

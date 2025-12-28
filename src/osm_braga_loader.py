"""
Utilities to download and export a richer street graph for Braga using OSMnx.

Because the repository is often used offline, this module separates the logic
that hits the OpenStreetMap APIs (requires internet) from the rest of the
simulation. Run the module manually on a machine with network access to
produce an updated `data/map_data.json` that can later be consumed by
`src/graph_builder.py`.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from math import cos, radians
from pathlib import Path
from typing import Any, Dict, Iterable, Tuple
import time

import networkx as nx
import requests

try:
    import osmnx as ox
except ImportError:  # pragma: no cover - only triggered offline without osmnx
    ox = None  # type: ignore


# Centro em plena Avenida da Liberdade (aprox. 41.5496, -8.4200)
DEFAULT_CENTER = (41.5496, -8.4200)
DEFAULT_RADIUS_KM = 5.0
DEFAULT_HIGHWAY_TYPES = (
    "motorway",
    "motorway_link",
    "trunk",
    "trunk_link",
    "primary",
    "primary_link",
    "secondary",
    "secondary_link",
    "tertiary",
    "tertiary_link",
    "residential"
)
DEFAULT_MAX_NODES = 6000
OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.openstreetmap.ru/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]


@dataclass
class ExportNode:
    node_id: str
    lat: float
    lon: float
    street_count: int | None = None
    highway: Any | None = None


@dataclass
class ExportEdge:
    source: str
    target: str
    length: float | None = None
    travel_time: float | None = None
    highway: Any | None = None
    speed_kph: float | None = None
    oneway: bool | None = None
    lanes: Any | None = None
    lanes_forward: Any | None = None
    lanes_backward: Any | None = None
    junction: Any | None = None


def _build_osm_filter(highway_types: Tuple[str, ...] | None) -> str | None:
    if not highway_types:
        return None
    escaped = "|".join(highway_types)
    return f'["highway"~"^({escaped})$"]'


def download_braga_graph(
    radius_km: float = DEFAULT_RADIUS_KM,
    center: Tuple[float, float] = DEFAULT_CENTER,
    highway_types: Tuple[str, ...] | None = DEFAULT_HIGHWAY_TYPES,
) -> nx.MultiDiGraph:
    """
    Downloads the Braga street network within `radius_km` using OSMnx.
    """
    if ox is None:  # pragma: no cover - depends on optional dependency
        raise ImportError(
            "osmnx is required to download the Braga graph. Install it with `pip install osmnx`."
        )

    G = ox.graph_from_point(
        center_point=center,
        dist=radius_km * 1000,
        dist_type="bbox",
        network_type="drive",
        simplify=True,
        custom_filter=_build_osm_filter(highway_types),
    )
    G = ox.add_edge_speeds(G)
    G = ox.add_edge_travel_times(G)
    return G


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
        "residential": 30,
        "service": 20,
    }
    return speeds.get(highway, 40)


def _coerce_speed_kph(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple, set)):
        for item in value:
            coerced = _coerce_speed_kph(item)
            if coerced is not None:
                return coerced
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _oneway_direction(tag: str | None) -> str:
    """Return oneway direction: 'forward', 'backward', or 'both'."""
    if not tag:
        return "both"
    tag = tag.strip().lower()
    if tag in {"yes", "true", "1"}:
        return "forward"
    if tag in {"-1", "reverse"}:
        return "backward"
    if tag in {"no", "false", "0", "reversible"}:
        return "both"
    return "both"


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    from math import asin, cos, radians, sin, sqrt

    R = 6371.0
    d_lat = radians(lat2 - lat1)
    d_lon = radians(lon2 - lon1)
    a = sin(d_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lon / 2) ** 2
    c = 2 * asin(sqrt(a))
    return R * c


def fallback_download(
    radius_km: float = DEFAULT_RADIUS_KM,
    center: Tuple[float, float] = DEFAULT_CENTER,
    highway_types: Tuple[str, ...] | None = DEFAULT_HIGHWAY_TYPES,
) -> Dict[str, Any]:
    lat, lon = center
    lat_buffer = radius_km / 111.32
    lon_buffer = radius_km / (111.32 * cos(radians(lat)))
    south, north = lat - lat_buffer, lat + lat_buffer
    west, east = lon - lon_buffer, lon + lon_buffer

    if highway_types:
        pattern = "|".join(highway_types)
        highway_filter = f'["highway"~"^({pattern})$"]'
    else:
        highway_filter = '["highway"]'

    overpass_query = f"""
[out:json][timeout:180];
(
  way{highway_filter}({south},{west},{north},{east});
);
(._;>;);
out body;
"""

    payload = _call_overpass(overpass_query)

    nodes_lookup: Dict[int, Dict[str, Any]] = {}
    for element in payload.get("elements", []):
        if element["type"] == "node":
            if "lat" not in element or "lon" not in element:
                continue
            nodes_lookup[element["id"]] = {
                "id": str(element["id"]),
                "lat": element["lat"],
                "lon": element["lon"],
            }

    edges: list[Dict[str, Any]] = []
    for element in payload.get("elements", []):
        if element["type"] != "way":
            continue
        tags = element.get("tags", {})
        highway = tags.get("highway")
        if highway_types and highway not in highway_types:
            continue
        oneway_tag = tags.get("oneway")
        oneway_dir = _oneway_direction(oneway_tag)
        oneway = oneway_dir != "both"
        lanes = tags.get("lanes")
        lanes_forward = tags.get("lanes:forward")
        lanes_backward = tags.get("lanes:backward")
        junction = tags.get("junction")
        nodes = element.get("nodes", [])
        for u, v in zip(nodes, nodes[1:]):
            if u not in nodes_lookup or v not in nodes_lookup:
                continue
            start = nodes_lookup[u]
            end = nodes_lookup[v]
            length_km = _haversine_km(start["lat"], start["lon"], end["lat"], end["lon"])
            speed = _estimate_speed(highway)
            travel_time_min = (length_km / speed) * 60 if speed else None

            base_edge = {
                "length_km": length_km,
                "travel_time_min": travel_time_min,
                "highway": highway,
                "speed_km/h": speed,
                "oneway": oneway,
                "lanes": lanes,
                "lanes_forward": lanes_forward,
                "lanes_backward": lanes_backward,
                "junction": junction,
            }

            if oneway_dir == "backward":
                edges.append(
                    {
                        **base_edge,
                        "source": end["id"],
                        "target": start["id"],
                    }
                )
            else:
                edges.append(
                    {
                        **base_edge,
                        "source": start["id"],
                        "target": end["id"],
                    }
                )
                if not oneway:
                    edges.append(
                        {
                            **base_edge,
                            "source": end["id"],
                            "target": start["id"],
                        }
                    )

    return {
        "nodes": [
            node
            for node in nodes_lookup.values()
            if node.get("lat") is not None and node.get("lon") is not None
        ],
        "edges": edges,
        "metadata": {
            "source": "overpass-api",
            "center": center,
            "radius_km": radius_km,
            "highway_filter": highway_types,
        },
    }


def _call_overpass(query: str, retries: int = 3, timeout: int = 180) -> Dict[str, Any]:
    """
    Makes a request to Overpass with basic retry/backoff and multiple endpoints.
    """
    last_exc: Exception | None = None
    for endpoint in OVERPASS_ENDPOINTS:
        for attempt in range(1, retries + 1):
            try:
                response = requests.post(
                    endpoint,
                    data={"data": query},
                    timeout=timeout,
                )
                response.raise_for_status()
                return response.json()
            except requests.RequestException as exc:
                last_exc = exc
                wait = min(5 * attempt, 20)
                print(f"Overpass request failed ({exc}) on {endpoint}. Retrying in {wait}s...")
                time.sleep(wait)
        print(f"Switching Overpass endpoint after repeated failures: {endpoint}")

    raise RuntimeError("All Overpass endpoints failed") from last_exc


def _node_records(G: nx.MultiDiGraph) -> Iterable[ExportNode]:
    for node_id, data in G.nodes(data=True):
        yield ExportNode(
            node_id=str(node_id),
            lat=data.get("y"),
            lon=data.get("x"),
            street_count=data.get("street_count"),
            highway=data.get("highway"),
        )


def _edge_records(G: nx.MultiDiGraph) -> Iterable[ExportEdge]:
    for u, v, data in G.edges(data=True):
        yield ExportEdge(
            source=str(u),
            target=str(v),
            length=data.get("length"),
            travel_time=data.get("travel_time"),
            highway=data.get("highway"),
            speed_kph=_coerce_speed_kph(data.get("speed_kph")),
            oneway=data.get("oneway"),
            lanes=data.get("lanes"),
            lanes_forward=data.get("lanes:forward"),
            lanes_backward=data.get("lanes:backward"),
            junction=data.get("junction"),
        )


def graph_to_json_dict(G: nx.MultiDiGraph, center: Tuple[float, float] = DEFAULT_CENTER) -> Dict[str, Any]:
    return {
        "nodes": [asdict(node) for node in _node_records(G)],
        "edges": [asdict(edge) for edge in _edge_records(G)],
        "metadata": {
            "source": "OSMnx",
            "center": center,
            "highway_filter": DEFAULT_HIGHWAY_TYPES,
        },
    }


def _cap_graph_data(
    payload: Dict[str, Any],
    center: Tuple[float, float],
    max_nodes: int | None = DEFAULT_MAX_NODES,
) -> Dict[str, Any]:
    if not max_nodes:
        return payload

    nodes = payload.get("nodes", [])
    if len(nodes) <= max_nodes:
        payload.setdefault("metadata", {})["capped_nodes"] = len(nodes)
        return payload

    center_lat, center_lon = center

    def dist2(node: Dict[str, Any]) -> float:
        lat = node.get("lat")
        lon = node.get("lon")
        if lat is None or lon is None:
            return float("inf")
        try:
            lat_val = float(lat)
            lon_val = float(lon)
        except (TypeError, ValueError):
            return float("inf")
        return (lat_val - center_lat) ** 2 + (lon_val - center_lon) ** 2

    nodes_sorted = sorted(nodes, key=dist2)[:max_nodes]
    allowed_ids = {node["id"] for node in nodes_sorted}
    edges = [
        edge
        for edge in payload.get("edges", [])
        if edge.get("source") in allowed_ids and edge.get("target") in allowed_ids
    ]

    payload = dict(payload)
    payload["nodes"] = nodes_sorted
    payload["edges"] = edges
    payload.setdefault("metadata", {})["capped_nodes"] = len(nodes_sorted)
    return payload


def save_graph(
    G: nx.MultiDiGraph,
    output_path: str | Path = "data/map_data.json",
    *,
    center: Tuple[float, float] = DEFAULT_CENTER,
    max_nodes: int | None = DEFAULT_MAX_NODES,
) -> Path:
    """
    Serialises the given graph to JSON so it can be consumed offline later.
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = graph_to_json_dict(G, center=center)
    payload = _cap_graph_data(payload, center=center, max_nodes=max_nodes)
    output_path.write_text(json.dumps(payload, indent=2))
    return output_path


def export_braga(
    radius_km: float = DEFAULT_RADIUS_KM,
    output_path: str | Path = "data/map_data.json",
    highway_types: Tuple[str, ...] | None = DEFAULT_HIGHWAY_TYPES,
    max_nodes: int | None = DEFAULT_MAX_NODES,
) -> Path:
    """
    Convenience wrapper that downloads Braga and immediately saves it.
    """
    if ox is not None:
        try:
            G = download_braga_graph(radius_km=radius_km, highway_types=highway_types)
        except (TypeError, ValueError) as exc:
            print(f"OSMnx download failed ({exc}). Falling back to Overpass API.")
        else:
            return save_graph(G, output_path, center=DEFAULT_CENTER, max_nodes=max_nodes)

    print("Using direct Overpass API fallback.")
    try:
        data = fallback_download(radius_km=radius_km, highway_types=highway_types)
    except RuntimeError as exc:
        raise RuntimeError(
            "Overpass fallback also falhou após várias tentativas. "
            "Tenta novamente mais tarde ou reduz o raio pesquisado."
        ) from exc
    capped = _cap_graph_data(data, center=DEFAULT_CENTER, max_nodes=max_nodes)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(data, indent=2))
    return output_path


if __name__ == "__main__":  # pragma: no cover - manual utility
    import argparse

    parser = argparse.ArgumentParser(description="Download Braga graph data")
    parser.add_argument("--radius", type=float, default=DEFAULT_RADIUS_KM)
    parser.add_argument("--output", type=Path, default=Path("data/map_data.json"))
    parser.add_argument(
        "--highways",
        type=str,
        default=",".join(DEFAULT_HIGHWAY_TYPES),
        help="Comma-separated highway tags to keep (default: main road classes)",
    )
    parser.add_argument(
        "--max-nodes",
        type=int,
        default=DEFAULT_MAX_NODES,
        help="Limit the number of nodes kept in the JSON (closest to center)",
    )
    args = parser.parse_args()

    print(f"Downloading Braga graph (~{args.radius} km radius)...")
    try:
        highways = tuple(h.strip() for h in args.highways.split(",") if h.strip())
        path = export_braga(
            radius_km=args.radius,
            output_path=args.output,
            highway_types=highways or None,
            max_nodes=args.max_nodes,
        )
    except ImportError as exc:
        raise SystemExit(str(exc))
    except RuntimeError as exc:
        raise SystemExit(str(exc))
    else:
        print(f"Saved graph to {path}")

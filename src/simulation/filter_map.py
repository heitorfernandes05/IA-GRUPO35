"""Filter map_data.json keeping only nodes within a radius from Avenida da Liberdade."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Dict, List, Sequence, Tuple, Set

from shapely.geometry import Point, shape
from shapely.prepared import prep


# Approximate coordinates for Avenida da Liberdade, Braga (lat, lon)
AVENIDA_DA_LIBERDADE = (41.54955, -8.42010)
EARTH_RADIUS_KM = 6371.0


def haversine_km(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    """Great-circle distance between two (lat, lon) points in kilometers."""
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    sin_dlat = math.sin(dlat / 2)
    sin_dlon = math.sin(dlon / 2)
    h = sin_dlat**2 + math.cos(lat1) * math.cos(lat2) * sin_dlon**2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))


def load_freguesias(path: Path | None) -> List[Tuple[str, object]]:
    """Load freguesia polygons from GeoJSON."""
    if not path or not path.exists():
        return []
    data = json.loads(path.read_text())
    polygons: List[Tuple[str, object]] = []
    for feature in data.get("features", []):
        geom = feature.get("geometry")
        if not geom:
            continue
        props = feature.get("properties", {}) or {}
        name = (
            props.get("name")
            or props.get("freguesia")
            or props.get("Freguesia")
            or props.get("fre_name")
            or props.get("LABEL")
        )
        if not name:
            continue
        polygons.append((name, prep(shape(geom))))
    return polygons


def assign_region(lat: float, lon: float, freguesias: Sequence[Tuple[str, object]]) -> str | None:
    if not freguesias:
        return None
    point = Point(lon, lat)
    for name, polygon in freguesias:
        if polygon.contains(point):
            return name
    return None


def filter_graph(
    data: Dict,
    radius_km: float,
    freguesias: Sequence[Tuple[str, object]],
) -> Dict[str, List[dict]]:
    """Return nodes/edges that fall within the radius and annotate freguesia."""
    nodes = data.get("nodes", [])
    edges = data.get("edges", [])

    kept_nodes = []
    for node in nodes:
        lat = node.get("lat")
        lon = node.get("lon")
        if lat is None or lon is None:
            continue
        dist = haversine_km((lat, lon), AVENIDA_DA_LIBERDADE)
        if dist <= radius_km:
            region = assign_region(lat, lon, freguesias)
            if region:
                node = dict(node)
                node["region"] = region
                props = dict(node.get("properties") or {})
                props["region"] = region
                node["properties"] = props
            kept_nodes.append(node)

    kept_ids = {str(node["id"]) for node in kept_nodes}
    kept_edges = [
        edge
        for edge in edges
        if str(edge.get("source")) in kept_ids and str(edge.get("target")) in kept_ids
    ]

    # Remove isolated components: keep only the largest connected component
    if kept_edges and kept_nodes:
        adj: Dict[str, Set[str]] = {nid: set() for nid in kept_ids}
        for edge in kept_edges:
            src = str(edge.get("source"))
            tgt = str(edge.get("target"))
            if src in adj and tgt in adj:
                adj[src].add(tgt)
                adj[tgt].add(src)

        visited: Set[str] = set()
        largest_component: Set[str] = set()

        for node_id in adj:
            if node_id in visited:
                continue
            stack = [node_id]
            comp: Set[str] = set()
            while stack:
                current = stack.pop()
                if current in visited:
                    continue
                visited.add(current)
                comp.add(current)
                stack.extend(adj[current] - visited)
            if len(comp) > len(largest_component):
                largest_component = comp

        if largest_component:
            kept_nodes = [node for node in kept_nodes if str(node["id"]) in largest_component]
            kept_ids = {str(node["id"]) for node in kept_nodes}
            kept_edges = [
                edge
                for edge in kept_edges
                if str(edge.get("source")) in kept_ids and str(edge.get("target")) in kept_ids
            ]

    return {"nodes": kept_nodes, "edges": kept_edges}


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Filtra um grafo JSON mantendo apenas nodos dentro de um raio definido a partir da Av. da Liberdade."
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=Path("data/map_data.json"),
        help="Ficheiro JSON original (default: data/map_data.json).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/filtered_graph.json"),
        help="Ficheiro onde gravar o resultado filtrado.",
    )
    parser.add_argument(
        "--radius",
        type=float,
        required=True,
        help="Raio em quilómetros a partir da Avenida da Liberdade.",
    )
    parser.add_argument(
        "--regions",
        type=Path,
        default=Path("data/braga_freguesias.geojson"),
        help="GeoJSON com as freguesias de Braga para anotar cada nodo.",
    )
    args = parser.parse_args()

    if not args.input.exists():
        raise FileNotFoundError(f"Ficheiro {args.input} não encontrado.")

    data = json.loads(args.input.read_text())
    freguesias = load_freguesias(args.regions)
    filtered = filter_graph(data, radius_km=args.radius, freguesias=freguesias)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(filtered, indent=2, ensure_ascii=False))

    print(
        f"Filtrado {len(filtered['nodes'])} nodos e {len(filtered['edges'])} arestas "
        f"dentro de {args.radius} km a partir da Avenida da Liberdade."
    )
    print(f"Resultado gravado em {args.output}")


if __name__ == "__main__":
    main()

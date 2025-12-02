"""
Build a Braga road graph relying exclusively on city2graph utilities.

The pipeline:
1. Loads the latest `data/map_data.json` (generated via any source).
2. Converts it into GeoDataFrames.
3. Uses city2graph's `gdf_to_nx` to produce a NetworkX graph suitable for
   downstream GeoAI tasks.
4. Exports the GeoDataFrames (nodes/edges) and a small JSON summary so other
   components (e.g., visualization) can use the same structure.
"""

from __future__ import annotations

import argparse
import json
from math import cos, radians
from pathlib import Path
from typing import Dict, List, Tuple

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
from city2graph.graph import gdf_to_nx, nx_to_gdf
from shapely.geometry import LineString, Point, mapping, shape
from sklearn.cluster import KMeans
from sklearn.neighbors import KDTree

if __package__ in (None, ""):
    import sys

    project_root = Path(__file__).resolve().parents[1]
    if str(project_root) not in sys.path:
        sys.path.append(str(project_root))

from src.osm_braga_loader import DEFAULT_CENTER

def _dist_km(lat: float, lon: float, center: Tuple[float, float]) -> float:
    """Approximate great-circle distance in km using small-distance approximation."""
    center_lat, center_lon = center
    lat_diff_km = (lat - center_lat) * 111.32
    lon_diff_km = (lon - center_lon) * 111.32 * cos(radians(center_lat))
    return (lat_diff_km ** 2 + lon_diff_km ** 2) ** 0.5


def _load_json(path: Path) -> Dict:
    with open(path) as f:
        return json.load(f)


def _build_gdfs(
    payload: Dict,
    center: Tuple[float, float],
    max_nodes: int | None,
    radius_km: float | None,
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    nodes = payload.get("nodes", [])
    edges = payload.get("edges", [])

    node_records: List[Dict] = []
    for node in nodes:
        lat = float(node.get("lat") or node.get("y"))
        lon = float(node.get("lon") or node.get("x"))
        distance_km = _dist_km(lat, lon, center)
        if radius_km is not None and distance_km > radius_km:
            continue
        node_records.append(
            {
                "node_id": str(node["id"]),
                "geometry": Point(lon, lat),
                "has_charger": node.get("has_charger", False),
                "demand_factor": node.get("demand_factor"),
                "_dist": distance_km,
            }
        )
    if max_nodes is not None and len(node_records) > max_nodes:
        node_records = sorted(node_records, key=lambda rec: rec["_dist"])[:max_nodes]
    allowed_node_ids = {rec["node_id"] for rec in node_records}
    node_lookup = {rec["node_id"]: rec["geometry"] for rec in node_records}

    edge_records: List[Dict] = []
    for idx, edge in enumerate(edges):
        src = str(edge.get("source") or edge.get("from"))
        tgt = str(edge.get("target") or edge.get("to"))
        src_pt = node_lookup.get(src)
        tgt_pt = node_lookup.get(tgt)
        if src_pt is None or tgt_pt is None:
            continue

        length_km = edge.get("length_km")
        if length_km is None and isinstance(edge.get("length"), (int, float)):
            length_km = edge["length"] / 1000.0

        travel_time = edge.get("travel_time_min")
        if travel_time is None and isinstance(edge.get("travel_time"), (int, float)):
            travel_time = edge["travel_time"] / 60.0

        if allowed_node_ids:
            if src not in allowed_node_ids or tgt not in allowed_node_ids:
                continue
        edge_records.append(
            {
                "edge_id": idx,
                "source": src,
                "target": tgt,
                "length_km": length_km,
                "travel_time_min": travel_time,
                "road_type": edge.get("road_type") or edge.get("highway"),
                "geometry": LineString([src_pt, tgt_pt]),
            }
        )

    nodes_gdf = gpd.GeoDataFrame(node_records, geometry="geometry")
    edges_gdf = gpd.GeoDataFrame(edge_records, geometry="geometry")
    return nodes_gdf, edges_gdf


def _summarise_graph(graph: nx.Graph) -> Dict:
    components = list(nx.connected_components(graph))
    largest = max((len(c) for c in components), default=0)
    avg_degree = sum(dict(graph.degree()).values()) / max(graph.number_of_nodes(), 1)
    return {
        "nodes": graph.number_of_nodes(),
        "edges": graph.number_of_edges(),
        "components": len(components),
        "largest_component_nodes": largest,
        "average_degree": avg_degree,
    }


def _load_region_polygons(region_path: Path) -> List[Tuple[object, str]]:
    data = json.loads(region_path.read_text())
    polygons: List[Tuple[object, str]] = []
    for feature in data.get("features", []):
        geom = feature.get("geometry")
        props = feature.get("properties", {})
        if not geom:
            continue
        name = None
        for key in [
            "name",
            "NAME",
            "nome",
            "Nome",
            "freguesia",
            "FREGUESIA",
            "parish",
            "Parish",
            "fre_name",
            "fre_name_upper",
            "fre_name_lower",
            "fre_name_long",
        ]:
            if key in props and props[key]:
                name = str(props[key])
                break
        if name is None:
            name = str(props.get("id", f"region_{len(polygons)+1}"))
        polygons.append((shape(geom), name))
    return polygons


def _assign_regions(
    nodes_gdf: gpd.GeoDataFrame,
    region_path: Path | None = None,
    cluster_count: int = 6,
) -> gpd.GeoDataFrame:
    if region_path and region_path.exists():
        polygons = _load_region_polygons(region_path)
        region_names = []
        for geom in nodes_gdf.geometry:
            assigned = "Desconhecido"
            for polygon, name in polygons:
                if polygon.contains(geom):
                    assigned = name
                    break
            region_names.append(assigned)
        nodes_gdf["region"] = region_names
        return nodes_gdf

    coords = np.array([[geom.x, geom.y] for geom in nodes_gdf.geometry])
    if len(coords) == 0:
        nodes_gdf["region"] = []
        return nodes_gdf
    n_clusters = min(cluster_count, len(coords))
    if n_clusters <= 1:
        nodes_gdf["region"] = ["Area"] * len(nodes_gdf)
        return nodes_gdf
    kmeans = KMeans(n_clusters=n_clusters, n_init=10, random_state=42)
    labels = kmeans.fit_predict(coords)
    nodes_gdf["region"] = [f"Cluster {label + 1}" for label in labels]
    return nodes_gdf


def _write_geojson(gdf: gpd.GeoDataFrame, path: Path) -> None:
    features = []
    for _, row in gdf.iterrows():
        props = {key: row[key] for key in gdf.columns if key != "geometry"}
        geom = mapping(row.geometry)
        features.append({"type": "Feature", "properties": props, "geometry": geom})
    payload = {
        "type": "FeatureCollection",
        "features": features,
        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
    }
    path.write_text(json.dumps(payload))


def _connect_or_remove_isolated(
    nodes_gdf: gpd.GeoDataFrame,
    edges_gdf: gpd.GeoDataFrame,
    max_distance_m: float = 120.0,
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    if nodes_gdf.empty:
        return nodes_gdf, edges_gdf

    degree: Dict[str, int] = {str(node_id): 0 for node_id in nodes_gdf["node_id"]}
    for src in edges_gdf["source"]:
        degree[str(src)] = degree.get(str(src), 0) + 1
    for tgt in edges_gdf["target"]:
        degree[str(tgt)] = degree.get(str(tgt), 0) + 1

    isolated_ids = [node_id for node_id, deg in degree.items() if deg == 0]
    if not isolated_ids:
        return nodes_gdf, edges_gdf

    lat_scale = 111.32
    lon_scale = 111.32 * np.cos(np.radians(nodes_gdf.geometry.y.values))
    scaled_coords = np.column_stack(
        (nodes_gdf.geometry.x.values * lon_scale, nodes_gdf.geometry.y.values * lat_scale)
    )
    tree = KDTree(scaled_coords)
    id_to_index = {str(node_id): idx for idx, node_id in enumerate(nodes_gdf["node_id"])}

    new_edges = []
    remove_ids = set()
    next_edge_id = edges_gdf["edge_id"].max() + 1 if "edge_id" in edges_gdf.columns else len(edges_gdf)

    for node_id in isolated_ids:
        idx = id_to_index.get(node_id)
        if idx is None:
            continue
        point = scaled_coords[idx].reshape(1, -1)
        distances, indices = tree.query(point, k=min(6, len(nodes_gdf)))
        connected = False
        for dist, neighbor_idx in zip(distances[0], indices[0]):
            if neighbor_idx == idx:
                continue
            neighbor_id = str(nodes_gdf.iloc[neighbor_idx]["node_id"])
            if degree.get(neighbor_id, 0) == 0:
                continue
            distance_m = dist * 1000.0
            if distance_m > max_distance_m:
                break
            geom = LineString([nodes_gdf.iloc[idx].geometry, nodes_gdf.iloc[neighbor_idx].geometry])
            new_edges.append(
                {
                    "edge_id": next_edge_id,
                    "source": node_id,
                    "target": neighbor_id,
                    "length_km": distance_m / 1000.0,
                    "travel_time_min": None,
                    "road_type": "connector",
                    "geometry": geom,
                }
            )
            next_edge_id += 1
            connected = True
            break
        if not connected:
            remove_ids.add(node_id)

    if remove_ids:
        nodes_gdf = nodes_gdf[~nodes_gdf["node_id"].astype(str).isin(remove_ids)].reset_index(drop=True)

    if new_edges:
        new_edges_gdf = gpd.GeoDataFrame(new_edges, geometry="geometry")
        edges_gdf = gpd.GeoDataFrame(
            pd.concat([edges_gdf, new_edges_gdf], ignore_index=True), geometry="geometry"
        )

    return nodes_gdf, edges_gdf


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Braga graph with city2graph")
    parser.add_argument("--input", type=Path, default=Path("data/map_data.json"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/city2graph_output"))
    parser.add_argument("--max-nodes", type=int, default=None)
    parser.add_argument(
        "--radius-km",
        type=float,
        default=7.0,
        help="Geographic radius (km) from city center to keep nodes/edges",
    )
    parser.add_argument(
        "--region-geojson",
        type=Path,
        default=None,
        help="Optional GeoJSON with freguesia polygons para colorir regiões",
    )
    parser.add_argument(
        "--cluster-count",
        type=int,
        default=6,
        help="Number of clusters when no region file is provided",
    )
    args = parser.parse_args()

    payload = _load_json(args.input)
    center = DEFAULT_CENTER
    nodes_gdf, edges_gdf = _build_gdfs(
        payload,
        center=center,
        max_nodes=args.max_nodes,
        radius_km=args.radius_km,
    )

    city_graph = gdf_to_nx(nodes=nodes_gdf, edges=edges_gdf, directed=False)
    if city_graph.number_of_nodes() == 0:
        raise RuntimeError("Graph could not be built; check input data.")

    undirected = city_graph.to_undirected()
    components = sorted(nx.connected_components(undirected), key=len, reverse=True)
    if components:
        largest_nodes = components[0]
        city_graph = city_graph.subgraph(largest_nodes).copy()

    nodes_gdf, edges_gdf = nx_to_gdf(city_graph)
    nodes_gdf = _assign_regions(nodes_gdf, args.region_geojson, args.cluster_count)
    nodes_gdf, edges_gdf = _connect_or_remove_isolated(nodes_gdf, edges_gdf)
    summary = _summarise_graph(gdf_to_nx(nodes=nodes_gdf, edges=edges_gdf, directed=False))

    args.output_dir.mkdir(parents=True, exist_ok=True)

    nodes_path = args.output_dir / "nodes.geojson"
    edges_path = args.output_dir / "edges.geojson"
    summary_path = args.output_dir / "summary.json"

    _write_geojson(nodes_gdf, nodes_path)
    _write_geojson(edges_gdf, edges_path)
    summary_path.write_text(json.dumps(summary, indent=2))

    print(f"Wrote nodes to {nodes_path}")
    print(f"Wrote edges to {edges_path}")
    print(f"Summary: {summary}")


if __name__ == "__main__":
    main()

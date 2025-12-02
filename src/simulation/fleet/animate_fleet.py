"""Animate fleet moving randomly on Braga graph."""
from __future__ import annotations

import json
import random
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

import plotly.graph_objects as go

Coord = Tuple[float, float]


def load_graph(graph_path: Path):
    data = json.loads(graph_path.read_text())
    nodes = {node["id"]: node for node in data["nodes"]}
    edges = data["edges"]
    adjacency: Dict[str, List[str]] = defaultdict(list)
    for edge in edges:
        src = str(edge.get("source"))
        tgt = str(edge.get("target"))
        if src in nodes and tgt in nodes:
            adjacency[src].append(tgt)
            adjacency[tgt].append(src)
    return nodes, edges, adjacency


def load_fleet(fleet_path: Path):
    return json.loads(fleet_path.read_text())


def random_walk(node_id: str, adjacency: Dict[str, List[str]], steps: int, nodes: Dict[str, dict]) -> List[Coord]:
    path = []
    current = node_id
    node_ids = list(nodes.keys())
    for _ in range(steps):
        node = nodes.get(current)
        if node:
            path.append((node["lon"], node["lat"]))
        neighbors = adjacency.get(current)
        if neighbors:
            current = random.choice(neighbors)
        else:
            current = random.choice(node_ids)
    node = nodes.get(current)
    if node:
        path.append((node["lon"], node["lat"]))
    return path


def build_animation(graph_path: Path, fleet_path: Path, steps: int, output: Path) -> Path:
    nodes, edges, adjacency = load_graph(graph_path)
    fleet = load_fleet(fleet_path)

    walks = {}
    for vehicle in fleet:
        start = vehicle.get("location_id")
        if start not in nodes:
            start = random.choice(list(nodes.keys()))
        walks[vehicle["vehicle_id"]] = random_walk(start, adjacency, steps, nodes)

    fig = go.Figure()
    for edge in edges:
        geom = edge.get("geometry")
        if not geom:
            continue
        xs = [c[0] for c in geom]
        ys = [c[1] for c in geom]
        fig.add_trace(
            go.Scattergeo(
                lon=xs,
                lat=ys,
                mode="lines",
                line=dict(color="#b0c4ff", width=1),
                hoverinfo="skip",
                showlegend=False,
            )
        )

    palette = {"electric": "#2ecc71", "combustion": "#e74c3c"}
    vehicle_colors = [palette.get(v.get("vehicle_type"), "#34495e") for v in fleet]

    initial_lon = [walks[v["vehicle_id"]][0][0] for v in fleet]
    initial_lat = [walks[v["vehicle_id"]][0][1] for v in fleet]
    texts = [f"{v['vehicle_id']} ({v['vehicle_type']})" for v in fleet]

    scatter = go.Scattergeo(
        lon=initial_lon,
        lat=initial_lat,
        mode="markers",
        marker=dict(symbol="square", size=10, color=vehicle_colors, line=dict(width=1, color="#111")),
        hovertext=texts,
        hoverinfo="text",
        name="Veículos",
    )
    fig.add_trace(scatter)

    frames = []
    for step in range(1, steps):
        lon = [walks[v["vehicle_id"]][step][0] for v in fleet]
        lat = [walks[v["vehicle_id"]][step][1] for v in fleet]
        frames.append(go.Frame(data=[go.Scattergeo(lon=lon, lat=lat, mode="markers")], name=str(step)))

    fig.frames = frames
    fig.update_layout(
        title="Random Fleet Movement",
        width=1200,
        height=800,
        geo=dict(
            projection_type="mercator",
            showcountries=False,
            showsubunits=False,
            showland=True,
            landcolor="#f5f5f5",
            bgcolor="#dfe9f3",
            fitbounds="locations",
        ),
        updatemenus=[
            dict(
                type="buttons",
                showactive=False,
                y=1.05,
                buttons=[
                    dict(label="Play", method="animate", args=[None, {"frame": {"duration": 500, "redraw": False}, "fromcurrent": True}]),
                    dict(label="Pause", method="animate", args=[[None], {"frame": {"duration": 0}, "mode": "immediate"}]),
                ],
            )
        ],
        sliders=[
            dict(
                steps=[dict(method="animate", args=[[str(k)], {"mode": "immediate", "frame": {"duration": 0}}], label=str(k)) for k in range(len(frames) + 1)],
                currentvalue=dict(prefix="Step: "),
            )
        ],
    )

    output.parent.mkdir(parents=True, exist_ok=True)
    fig.write_html(output, auto_open=False)
    return output


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Animate fleet along random paths")
    parser.add_argument("--graph", type=Path, default=Path("data/filtered_graph.json"))
    parser.add_argument("--fleet", type=Path, default=Path("data/fleet_demo.json"))
    parser.add_argument("--steps", type=int, default=60)
    parser.add_argument("--output", type=Path, default=Path("results/fleet_animation.html"))
    args = parser.parse_args()

    out = build_animation(args.graph, args.fleet, args.steps, args.output)
    print(f"Animation stored at {out}")


if __name__ == "__main__":
    main()

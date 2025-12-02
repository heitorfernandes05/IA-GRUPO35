from __future__ import annotations
import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import base64
import streamlit as st
from streamlit.components.v1 import html


# =========================================================
# VEHICLE MODEL
# =========================================================
@dataclass
class VehicleState:
    vehicle_id: str
    vehicle_type: str
    current: str
    target: Optional[str]
    previous: Optional[str]
    progress: float
    speed: float
    color: List[int]
    lon: float
    lat: float


TYPE_COLORS = {
    "elétrico": [46, 204, 113],       # green
    "combustão": [231, 76, 60]        # red
}

RANDOM_COLORS = [
    [241, 196, 15],  # yellow
    [230, 126, 34],  # orange
    [155, 89, 182],  # purple
    [52, 152, 219],  # blue
    [52, 73, 94],    # dark gray
    [26, 188, 156],  # teal
]


# =========================================================
# GRAPH LOADING
# =========================================================
@st.cache_data
def load_graph(graph_path: str):
    data = json.loads(Path(graph_path).read_text())

    nodes = {
        str(n["id"]): {
            **n,
            "lat": float(n["lat"]),
            "lon": float(n["lon"]),
            "region": n.get("region", n.get("properties", {}).get("region", "Desconhecido")),
        }
        for n in data.get("nodes", [])
    }

    edges = []
    adjacency: Dict[str, List[str]] = {nid: [] for nid in nodes}

    for e in data.get("edges", []):
        src = str(e["source"])
        tgt = str(e["target"])

        if src in nodes and tgt in nodes:
            adjacency[src].append(tgt)
            adjacency[tgt].append(src)

            geom = e.get("geometry")
            if not geom:
                geom = [
                    [nodes[src]["lon"], nodes[src]["lat"]],
                    [nodes[tgt]["lon"], nodes[tgt]["lat"]],
                ]

            edges.append({"path": geom})

    lats = [n["lat"] for n in nodes.values()]
    lons = [n["lon"] for n in nodes.values()]
    center = (sum(lons) / len(lons), sum(lats) / len(lats))

    return nodes, edges, adjacency, center


def encode_icon(path: str) -> str:
    """Return a base64 data URL for the PNG icon."""
    with open(path, "rb") as f:
        data = f.read()
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def load_fleet(path: Optional[str]):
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


# =========================================================
# VEHICLE MOVEMENT
# =========================================================
def choose_next(current: str, previous: Optional[str],
                adjacency: Dict[str, List[str]], rng: random.Random):
    neighbors = adjacency.get(current, [])
    if not neighbors:
        return None
    options = [n for n in neighbors if n != previous] or neighbors
    return rng.choice(options)


def create_vehicle(
    vid: str,
    start: str,
    vtype: str,
    color: List[int],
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
        current=start,
        target=target,
        previous=None,
        progress=progress,
        speed=speed,
        color=color,
        lon=lon,
        lat=lat,
    )


# =========================================================
# STREAMLIT APPLICATION
# =========================================================
def main() -> None:
    st.set_page_config(layout="wide", page_icon="🚖", page_title="TaxiGreen BRAGA")
    st.title("🚕 TaxiGreen BRAGA")

    # Sidebar
    graph_path_str = st.sidebar.text_input("Graph JSON", "data/filtered_graph.json")
    fleet_path_str = st.sidebar.text_input("Fleet JSON", "data/fleet_demo.json")
    speed_mult = st.sidebar.slider("Speed multiplier", 0.1, 3.0, 1.0)
    running = st.sidebar.checkbox("Animate", True)

    graph_path = Path(graph_path_str).expanduser()
    fleet_path = Path(fleet_path_str).expanduser() if fleet_path_str.strip() else None

    # Load graph
    nodes, edges, adjacency, center = load_graph(str(graph_path))

    # Initialise vehicles once
    if "vehicles" not in st.session_state:
        rng = random.Random(42)
        vehicles: List[VehicleState] = []

        for vdata in load_fleet(str(fleet_path) if fleet_path else None):
            vid = str(vdata.get("vehicle_id"))
            start = str(vdata.get("location_id"))
            vtype = vdata.get("vehicle_type", "unknown")
            color = TYPE_COLORS.get(vtype, rng.choice(RANDOM_COLORS))
            vehicles.append(
                create_vehicle(vid, start, vtype, color, adjacency, nodes, rng)
            )

        st.session_state.vehicles = vehicles
        st.session_state.rng = rng

    vehicles: List[VehicleState] = st.session_state.vehicles
    rng: random.Random = st.session_state.rng  # noqa: F841

    # Colours by region
    region_palette = [
        [231, 76, 60],
        [46, 204, 113],
        [52, 152, 219],
        [155, 89, 182],
        [241, 196, 15],
        [230, 126, 34],
        [26, 188, 156],
        [52, 73, 94],
    ]

    regions = sorted({n.get("region", "Desconhecido") for n in nodes.values()})
    region_to_color = {reg: region_palette[i % len(region_palette)]
                       for i, reg in enumerate(regions)}

    node_payload = [
        {
            "id": nid,
            "lon": data["lon"],
            "lat": data["lat"],
            "region": data.get("region", "Desconhecido"),
            "color": region_to_color.get(data.get("region", "Desconhecido"),
                                         [200, 200, 200]),
        }
        for nid, data in nodes.items()
    ]

    edge_payload = edges
    adjacency_payload = adjacency

    vehicle_payload = [
        {
            "id": v.vehicle_id,
            "type": v.vehicle_type,
            "current": v.current,
            "target": v.target,
            "previous": v.previous,
            "progress": v.progress,
            "speed": v.speed,
            "color": v.color,
            "lon": v.lon,
            "lat": v.lat,
        }
        for v in vehicles
    ]

    # Local icons encoded as base64 + payload for the HTML
    html_payload = {
        "nodes": node_payload,
        "edges": edge_payload,
        "adjacency": adjacency_payload,
        "vehicles": vehicle_payload,
        "center": {"lon": center[0], "lat": center[1]},
        "running": running,
        "speed": speed_mult,
        "images": {
            "electric": encode_icon("src/simulation/images/electric_car.png"),
            "combustion": encode_icon("src/simulation/images/combustion_car.png"),
        },
    }

    # Encode entire payload safely as base64 so it cannot break <script>
    payload_str = json.dumps(html_payload)
    payload_b64 = base64.b64encode(payload_str.encode("utf-8")).decode("ascii")

    html_template = """
<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8" />
  <script src="https://unpkg.com/deck.gl@8.9.0/dist.min.js"></script>
  <style>
    body { margin: 0; background: #0b0b0b; }
    #deck-container { position: absolute; top: 0; bottom: 0; left: 0; right: 0; }
  </style>
</head>
<body>
  <div id="deck-container"></div>
  <script>
    // Decode payload from base64-encoded JSON
    const payload = JSON.parse(atob('%(payload_b64)s'));

    const nodes = payload.nodes;
    const edges = payload.edges;
    const adjacency = payload.adjacency;
    const viewCenter = payload.center;
    const images = payload.images || {};
    let fleet = payload.vehicles;
    let running = Boolean(payload.running);
    let speedMult = Number(payload.speed) || 1.0;

    const nodeLookup = {};
    nodes.forEach(function(n) { nodeLookup[n.id] = n; });

    const deckgl = new deck.DeckGL({
      container: 'deck-container',
      initialViewState: {
        longitude: viewCenter.lon,
        latitude: viewCenter.lat,
        zoom: 13.5,
        pitch: 0,
        bearing: 0
      },
      controller: true,
      getTooltip: info => {
        if (!info.object) return null;
        if (info.layer && info.layer.id === 'nodes') {
          return { html: `<b>ID:</b> ${info.object.id}<br><b>Freguesia:</b> ${info.object.region}` };
        }
        if (info.layer && info.layer.id && info.layer.id.startsWith('fleet')) {
          return { html: `<b>Táxi:</b> ${info.object.id}<br><b>Tipo:</b> ${info.object.type}` };
        }
        return null;
      }
    });

    const edgesLayer = new deck.PathLayer({
      id: 'edges',
      data: edges,
      getPath: d => d.path,
      getColor: [120, 152, 200],
      widthMinPixels: 2
    });

    const nodesLayer = new deck.ScatterplotLayer({
      id: 'nodes',
      data: nodes,
      getPosition: d => [d.lon, d.lat],
      getFillColor: d => d.color,
      getRadius: 3,
      radiusMinPixels: 2,
      pickable: true
    });

    // ---- "Custom" Taxi layer: IconLayer + TextLayer together ----
    function createTaxiLayers(data, images) {
      const iconLayer = new deck.IconLayer({
        id: 'fleet-icons',
        data: data,
        getPosition: d => [d.lon, d.lat],
        // per-datum icon using data URL (see IconLayer getIcon with url) :contentReference[oaicite:1]{index=1}
        getIcon: d => ({
          url: d.type === "elétrico" ? images.electric : images.combustion,
          width: 700,
          height: 848,
          anchorY: 848
        }),
        sizeUnits: 'pixels',
        getSize: 32,
        pickable: true
      });

      const labelLayer = new deck.TextLayer({
        id: 'fleet-labels',
        data: data,
        getPosition: d => [d.lon, d.lat],
        getText: d => d.id,
        getSize: 12,
        getColor: [255, 255, 255],
        getTextAnchor: 'middle',
        getAlignmentBaseline: 'bottom'
      });

      return [iconLayer, labelLayer];
    }

    let taxiLayers = createTaxiLayers(fleet, images);

    deckgl.setProps({
      layers: [edgesLayer, nodesLayer].concat(taxiLayers)
    });

    function chooseNext(current, previous) {
      const neighbors = adjacency[current] || [];
      if (!neighbors.length) return null;
      const filtered = neighbors.filter(n => n !== previous);
      const choices = filtered.length ? filtered : neighbors;
      const idx = Math.floor(Math.random() * choices.length);
      return choices[idx];
    }

    function advanceVehicle(vehicle, dt) {
      if (!vehicle.target || !nodeLookup[vehicle.target]) {
        vehicle.target = chooseNext(vehicle.current, vehicle.previous);
        vehicle.progress = 0;
      }
      vehicle.progress += vehicle.speed * speedMult * dt;
      while (vehicle.target && vehicle.progress >= 1) {
        vehicle.previous = vehicle.current;
        vehicle.current = vehicle.target;
        vehicle.progress -= 1;
        vehicle.target = chooseNext(vehicle.current, vehicle.previous);
      }
      const start = nodeLookup[vehicle.current];
      if (!start) return;
      if (vehicle.target && nodeLookup[vehicle.target]) {
        const end = nodeLookup[vehicle.target];
        const t = Math.max(0, Math.min(1, vehicle.progress));
        vehicle.lon = start.lon + (end.lon - start.lon) * t;
        vehicle.lat = start.lat + (end.lat - start.lat) * t;
      } else {
        vehicle.lon = start.lon;
        vehicle.lat = start.lat;
      }
    }

    function updateTaxiLayers() {
      const fresh = fleet.map(v => Object.assign({}, v));
      taxiLayers = createTaxiLayers(fresh, images);
      deckgl.setProps({
        layers: [edgesLayer, nodesLayer].concat(taxiLayers)
      });
    }

    function step(dt) {
      if (!running) return;
      fleet.forEach(v => advanceVehicle(v, dt));
      updateTaxiLayers();
    }

    let lastTs = performance.now();
    function animate(ts) {
      const dt = (ts - lastTs) / 1000;
      lastTs = ts;
      if (running) {
        step(dt);
      }
      requestAnimationFrame(animate);
    }
    requestAnimationFrame(animate);
  </script>
</body>
</html>
""" % {"payload_b64": payload_b64}

    html(html_template, height=900, scrolling=False)


if __name__ == "__main__":
    main()

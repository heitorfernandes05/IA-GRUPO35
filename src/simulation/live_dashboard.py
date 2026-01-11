from __future__ import annotations
import json
import random
import sys
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional

import base64
import streamlit as st
from streamlit.components.v1 import html

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.simulation.fleet.animate_fleet import choose_next, load_fleet
from src.simulation.request_generator import (
    _build_request_candidates,
    _start_state_server,
    write_request_candidates,
)
from src.simulation.traffic_simulation import start_traffic_writer
from scripts.assignment_loop import assignment_loop_thread

MIN_AUTONOMY_ELECTRIC = 40.0
MIN_AUTONOMY_COMBUSTION = 35.0


# =========================================================
# GRAPH LOADING
# =========================================================
def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    from math import asin, cos, radians, sin, sqrt

    r = 6371.0
    d_lat = radians(lat2 - lat1)
    d_lon = radians(lon2 - lon1)
    a = sin(d_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lon / 2) ** 2
    return 2 * r * asin(sqrt(a))


_SPEED_BY_HIGHWAY = {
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
    adjacency_directed: Dict[str, List[str]] = {nid: [] for nid in nodes}
    adjacency_undirected: Dict[str, List[str]] = {nid: [] for nid in nodes}

    for e in data.get("edges", []):
        src = str(e["source"])
        tgt = str(e["target"])

        if src in nodes and tgt in nodes:
            adjacency_directed[src].append(tgt)
            adjacency_undirected[src].append(tgt)
            adjacency_undirected[tgt].append(src)

            geom = e.get("geometry")
            if not geom:
                geom = [
                    [nodes[src]["lon"], nodes[src]["lat"]],
                    [nodes[tgt]["lon"], nodes[tgt]["lat"]],
                ]

            length_km = e.get("length_km")
            if length_km is None and e.get("length") is not None:
                length_km = float(e["length"]) / 1000.0
            if length_km is None:
                length_km = _haversine_km(
                    nodes[src]["lat"],
                    nodes[src]["lon"],
                    nodes[tgt]["lat"],
                    nodes[tgt]["lon"],
                )

            speed_kph = e.get("speed_kph")
            if speed_kph is None:
                speed_kph = _SPEED_BY_HIGHWAY.get(e.get("highway"), 40)

            edges.append(
                {
                    "path": geom,
                    "source": src,
                    "target": tgt,
                    "length_km": length_km,
                    "speed_kph": speed_kph,
                }
            )

    lats = [n["lat"] for n in nodes.values()]
    lons = [n["lon"] for n in nodes.values()]
    center = (sum(lons) / len(lons), sum(lats) / len(lats))

    return nodes, edges, adjacency_directed, adjacency_undirected, center


def _min_autonomy_for_type(vehicle_type: str) -> float | None:
    vtype = (vehicle_type or "").lower()
    if vtype.startswith("el"):
        return MIN_AUTONOMY_ELECTRIC
    if vtype.startswith("co"):
        return MIN_AUTONOMY_COMBUSTION
    return None


def _resolve_vehicle_position(
    vdata: dict,
    adjacency: Dict[str, List[str]],
    nodes: Dict[str, dict],
    rng: random.Random,
) -> tuple[str, str | None, str | None, float, float, float, float]:
    current_raw = vdata.get("current") or vdata.get("location_id")
    current = str(current_raw) if current_raw is not None else ""
    if current not in nodes:
        current = rng.choice(list(nodes.keys()))

    previous = vdata.get("previous")
    previous = str(previous) if previous is not None else None

    target = vdata.get("target")
    target = str(target) if target is not None else None
    if target is not None and target not in nodes:
        target = None

    progress = vdata.get("progress")
    try:
        progress_val = float(progress) if progress is not None else None
    except (TypeError, ValueError):
        progress_val = None
    if progress_val is None:
        progress_val = rng.uniform(0.0, 0.4)
    progress_val = max(0.0, min(1.0, progress_val))

    speed = vdata.get("speed")
    try:
        speed_val = float(speed) if speed is not None else None
    except (TypeError, ValueError):
        speed_val = None
    if speed_val is None:
        speed_val = rng.uniform(0.2, 0.6)
    speed_val = max(0.0, min(1.0, speed_val))

    if target is None:
        target = choose_next(current, previous, adjacency, rng)

    lon = vdata.get("lon")
    lat = vdata.get("lat")
    try:
        lon_val = float(lon) if lon is not None else None
        lat_val = float(lat) if lat is not None else None
    except (TypeError, ValueError):
        lon_val = None
        lat_val = None
    if lon_val is None or lat_val is None:
        base = nodes[current]
        lon_val = float(base["lon"])
        lat_val = float(base["lat"])
        if target and target in nodes:
            dst = nodes[target]
            lon_val += (float(dst["lon"]) - lon_val) * progress_val
            lat_val += (float(dst["lat"]) - lat_val) * progress_val

    return current, target, previous, progress_val, speed_val, lon_val, lat_val


def _build_vehicle_payload(
    vdata: dict,
    adjacency: Dict[str, List[str]],
    nodes: Dict[str, dict],
    rng: random.Random,
) -> dict:
    vid_raw = vdata.get("id") or vdata.get("vehicle_id")
    vid = str(vid_raw) if vid_raw is not None else ""
    vtype = vdata.get("type") or vdata.get("vehicle_type", "unknown")
    capacity = vdata.get("capacity")
    autonomy_max = vdata.get("autonomy_max")
    min_autonomy = vdata.get("min_autonomy")
    if min_autonomy is None:
        min_autonomy = _min_autonomy_for_type(vtype)
    initial_autonomy = vdata.get("initial_autonomy")
    if initial_autonomy is None:
        initial_autonomy = vdata.get("autonomy_current") or vdata.get("current_autonomy")
    base_consumption = vdata.get("base_consumption")
    consumption_cost = vdata.get("consumption_cost", vdata.get("cost_per_km"))
    current, target, previous, progress, speed, lon, lat = _resolve_vehicle_position(
        vdata, adjacency, nodes, rng
    )
    request_id = vdata.get("request_id")
    state = vdata.get("state")
    route_phase = vdata.get("route_phase")
    if not state:
        occupied_flag = bool(vdata.get("occupied", False))
        if route_phase == "refuel":
            state = "refuel"
        elif route_phase == "dropoff":
            state = "occupied"
        elif route_phase == "pickup":
            state = "assigned"
        elif occupied_flag:
            state = "occupied"
        elif request_id:
            state = "assigned"
        else:
            state = "idle"
    route = vdata.get("route") or []
    route_to_pickup = vdata.get("route_to_pickup") or []
    route_to_dropoff = vdata.get("route_to_dropoff") or []
    route_phase = vdata.get("route_phase")
    route_index = vdata.get("route_index")
    try:
        route_index_val = int(route_index) if route_index is not None else 0
    except (TypeError, ValueError):
        route_index_val = 0
    current_speed_kph = vdata.get("current_speed_kph")
    current_autonomy = vdata.get("current_autonomy")
    if current_autonomy is None:
        current_autonomy = initial_autonomy
    consumption = vdata.get("consumption")
    if consumption is None:
        consumption = base_consumption

    return {
        "id": vid,
        "type": vtype,
        "capacity": capacity,
        "autonomy_max": autonomy_max,
        "min_autonomy": min_autonomy,
        "initial_autonomy": initial_autonomy,
        "base_consumption": base_consumption,
        "consumption_cost": consumption_cost,
        "request_id": request_id,
        "state": state,
        "route": route,
        "route_to_pickup": route_to_pickup,
        "route_to_dropoff": route_to_dropoff,
        "route_phase": route_phase,
        "route_index": route_index_val,
        "current_speed_kph": current_speed_kph,
        "current_autonomy": current_autonomy,
        "consumption": consumption,
        "lon": lon,
        "lat": lat,
        "current": current,
        "target": target,
        "previous": previous,
        "progress": progress,
        "speed": speed,
    }


def encode_icon(path: str) -> str:
    """Return a base64 data URL for the PNG icon."""
    with open(path, "rb") as f:
        data = f.read()
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


# =========================================================
# STREAMLIT APPLICATION
# =========================================================
def main() -> None:
    st.set_page_config(layout="wide", page_icon="🚖", page_title="TaxiGreen Braga")
    st.title("🚕 TaxiGreen Braga")

    # Sidebar
    st.sidebar.markdown("### Legenda")
    legend_items = [
        ("Táxi elétrico (livre)", "src/simulation/images/electric_car.png"),
        ("Táxi elétrico (ocupado)", "src/simulation/images/electric_car_full.png"),
        ("Táxi combustão (livre)", "src/simulation/images/combustion_car.png"),
        ("Táxi combustão (ocupado)", "src/simulation/images/combustion_car_full.png"),
        ("Posto de combustível", "src/simulation/images/gas_station.png"),
        ("Posto de recarga", "src/simulation/images/charge_station.png"),
        ("Ponto de recolha", "src/simulation/images/pick-up_inactive.png"),
        ("Pedido ativo (pick-up)", "src/simulation/images/pick-up_active.png"),
        ("Pedido premium (pick-up)", "src/simulation/images/pick-up_active_premium.png"),
        ("Pedido ativo (drop-off)", "src/simulation/images/drop-off_active.png"),
        ("Pedido premium (drop-off)", "src/simulation/images/drop-off_active_premium.png"),
    ]
    legend_icons = {path: encode_icon(path) for _, path in legend_items}
    for label, path in legend_items:
        st.sidebar.markdown(
            (
                "<div style=\"display:flex;align-items:center;gap:8px;margin:6px 0;\">"
                f"<img src=\"{legend_icons[path]}\" style=\"height:24px;width:auto;\"/>"
                f"<span>{label}</span>"
                "</div>"
            ),
            unsafe_allow_html=True,
        )
    st.sidebar.markdown("### Táxis")
    fleet_path = Path("data/fleet_demo.json")
    fleet_data = load_fleet(str(fleet_path))
    total_fleet = max(1, len(fleet_data))
    taxi_count = st.sidebar.slider("Número de táxis", 1, total_fleet, min(20, total_fleet))
    speed_mult = st.sidebar.slider("Multiplicador de velocidade", 0.1, 3.0, 1.0)
    consumption_mult = st.sidebar.slider("Multiplicador de consumo", 0.5, 3.0, 1.0)
    st.sidebar.markdown("### Atribuição automática")
    auto_assign = st.sidebar.checkbox("Ativar atribuição automática", True)
    assignment_algorithms = ["greedy", "astar"]
    algo_choice = st.sidebar.selectbox(
        "Estratégia de atribuição",
        assignment_algorithms,
        index=0,
    )
    assign_speed = st.sidebar.slider("Velocidade média (km/h) para ETA", 10, 80, 30)
    assign_interval = st.sidebar.slider("Intervalo da atribuição (s)", 0.5, 5.0, 1.5)
    st.sidebar.markdown("### Algoritmo de rota (pickup -> dropoff)")
    route_algorithms = ["astar", "bfs", "dfs", "greedy"]
    route_algo = st.sidebar.selectbox("Algoritmo de rota", route_algorithms, index=0)
    min_interval = st.sidebar.slider("Intervalo mínimo (s)", 1, 60, 10)
    max_interval = st.sidebar.slider("Intervalo máximo (s)", 5, 60, 30)
    expiry_seconds = st.sidebar.slider("Expiração (s)", 30, 900, 300)
    max_active = st.sidebar.slider("Máx. pedidos ativos", 2, 200, 40)
    running = st.sidebar.checkbox("Animar", True)

    prev_assignment_algo = st.session_state.get("assignment_algo")
    st.session_state.assignment_algo = algo_choice
    st.session_state.route_algo_choice = route_algo
    if prev_assignment_algo is not None and prev_assignment_algo != algo_choice:
        stop_event = st.session_state.get("assign_stop")
        if stop_event:
            stop_event.set()
        thread = st.session_state.get("assign_thread")
        if thread and thread.is_alive():
            thread.join(timeout=0.2)
        st.session_state.pop("assign_thread", None)
        st.session_state.pop("assign_stop", None)
        st.session_state.pop("vehicles", None)
        st.session_state.pop("rng", None)
        st.session_state.pop("simulation_initialized", None)

    graph_path = Path("data/filtered_graph.json")
    if not fleet_data:
        fleet_data = load_fleet(str(fleet_path))

    # Load graph
    nodes, edges, adjacency, adjacency_undirected, center = load_graph(str(graph_path))

    # Initialise vehicles once
    if "vehicles" not in st.session_state:
        rng = random.Random(42)
        vehicles: List[dict] = []

        for vdata in fleet_data:
            vehicles.append(_build_vehicle_payload(vdata, adjacency, nodes, rng))

        st.session_state.vehicles = vehicles
        st.session_state.rng = rng

    vehicles: List[dict] = st.session_state.vehicles
    rng: random.Random = st.session_state.rng  # noqa: F841

    # Start/stop assignment thread
    if "assign_thread" not in st.session_state:
        st.session_state.assign_thread = None
        st.session_state.assign_stop = None

    def _ensure_assignment_thread():
        if st.session_state.assign_thread and st.session_state.assign_thread.is_alive():
            return
        stop_event = threading.Event()
        thread = threading.Thread(
            target=assignment_loop_thread,
            args=(
                graph_path,
                Path("data/fleet_state.json"),
                Path("data/requests_state.json"),
                float(assign_speed),
                float(assign_interval),
                algo_choice,
                route_algo,
                stop_event,
            ),
            daemon=True,
        )
        thread.start()
        st.session_state.assign_thread = thread
        st.session_state.assign_stop = stop_event

    def _stop_assignment_thread():
        if st.session_state.assign_stop:
            st.session_state.assign_stop.set()
        thread = st.session_state.assign_thread
        if thread and thread.is_alive():
            thread.join(timeout=0.2)
        st.session_state.assign_thread = None
        st.session_state.assign_stop = None

    if auto_assign:
        _ensure_assignment_thread()
    else:
        _stop_assignment_thread()

    # Colours by region
    region_palette = [
      [166, 206, 227],  # light blue
      [31, 120, 180],   # blue
      [178, 223, 138],  # light green
      [51, 160, 44],    # green
      [251, 154, 153],  # pinkish
      [227, 26, 28],    # red
      [253, 191, 111],  # light orange
      [255, 127, 0],    # orange
      [202, 178, 214],  # lavender
      [106, 61, 154],   # purple
      [255, 255, 153],  # pale yellow
      [177, 89, 40],    # brown/orange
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

    vehicle_source = vehicles[:taxi_count]
    vehicle_payload = vehicle_source

    # Seed fleet state file with current selection so the assignment loop/JS sync use the same count.
    fleet_state_path = Path("data/fleet_state.json")
    fleet_state_path.write_text(
        json.dumps({"timestamp": int(time.time() * 1000), "vehicles": vehicle_payload}, indent=2)
    )

    if "simulation_initialized" not in st.session_state:
        now_ms = int(time.time() * 1000)
        Path("data/requests_state.json").write_text(
            json.dumps({"timestamp": now_ms, "requests": [], "active_nodes": []}, indent=2)
        )
        Path("data/request_path.json").write_text(
            json.dumps({"timestamp": now_ms, "requests": []}, indent=2)
        )
        st.session_state.simulation_initialized = True

    candidates = _build_request_candidates(nodes, adjacency_undirected, rng)
    candidate_payload = [
        {"id": node_id, "region": meta["region"], "zone": meta["zone"]}
        for node_id, meta in candidates.items()
    ]

    if "request_candidates_written" not in st.session_state:
        write_request_candidates("data/request_candidates.json", candidates, nodes)
        st.session_state.request_candidates_written = True

    fuel_stations_path = Path("data/fuel_stations.json")
    if fuel_stations_path.exists():
        fuel_stations = json.loads(fuel_stations_path.read_text())
    else:
        fuel_stations = []

    if "traffic_writer_started" not in st.session_state:
        start_traffic_writer(str(graph_path), output_path="data/traffic_state.json")
        st.session_state.traffic_writer_started = True

    requests_port = _start_state_server("data/requests_state.json", "/requests", 8766)
    fleet_port = _start_state_server("data/fleet_state.json", "/fleet", 8776)
    traffic_port = _start_state_server("data/traffic_state.json", "/traffic", 8786)
    request_paths_port = _start_state_server("data/request_path.json", "/request_paths", 8796)
    summary_metrics_path = Path("data/summary_metrics.json")
    if not summary_metrics_path.exists():
        summary_metrics_path.write_text(
            json.dumps(
                {"timestamp": int(time.time() * 1000), "summaries": []},
                indent=2,
                ensure_ascii=False,
            )
        )
    summary_metrics_port = _start_state_server(
        "data/summary_metrics.json", "/summary_metrics", 8806
    )

    if min_interval > max_interval:
        min_interval, max_interval = max_interval, min_interval
    max_interval = min(max_interval, 60)

    # Local icons encoded as base64 + payload for the HTML
    search_algorithm = "A*" if route_algo == "astar" else route_algo.upper()
    route_algorithms_label = ["A*", "BFS", "DFS", "GREEDY"]
    html_payload = {
        "nodes": node_payload,
        "edges": edge_payload,
        "adjacency": adjacency_payload,
        "vehicles": vehicle_payload,
        "center": {"lon": center[0], "lat": center[1]},
        "running": running,
        "speed": speed_mult,
        "consumption_mult": consumption_mult,
        "request_candidates": candidate_payload,
        "search_algorithm": search_algorithm,
        "fleet_port": fleet_port,
        "requests_port": requests_port,
        "traffic_port": traffic_port,
        "request_paths_port": request_paths_port,
        "summary_metrics_port": summary_metrics_port,
        "assignment_algorithm": algo_choice,
        "assignment_algorithms": assignment_algorithms,
        "route_algorithms": route_algorithms_label,
        "requests_cfg": {
            "min_interval": float(min_interval),
            "max_interval": float(max_interval),
            "expiry_seconds": float(expiry_seconds),
            "max_active": int(max_active),
        },
        "images": {
            "electric": encode_icon("src/simulation/images/electric_car.png"),
            "combustion": encode_icon("src/simulation/images/combustion_car.png"),
            "electric_full": encode_icon("src/simulation/images/electric_car_full.png"),
            "combustion_full": encode_icon("src/simulation/images/combustion_car_full.png"),
            "gas_station": encode_icon("src/simulation/images/gas_station.png"),
            "charge_station": encode_icon("src/simulation/images/charge_station.png"),
            "pickup_active": encode_icon("src/simulation/images/pick-up_active.png"),
            "pickup_active_premium": encode_icon("src/simulation/images/pick-up_active_premium.png"),
            "pickup_inactive": encode_icon("src/simulation/images/pick-up_inactive.png"),
            "dropoff_active": encode_icon("src/simulation/images/drop-off_active.png"),
            "dropoff_active_premium": encode_icon("src/simulation/images/drop-off_active_premium.png"),
        },
        "fuel_stations": fuel_stations,
    }

    # Encode entire payload safely as base64 so it cannot break <script>
    payload_str = json.dumps(html_payload)
    payload_b64 = base64.b64encode(payload_str.encode("utf-8")).decode("ascii")

    assets_dir = Path("src/simulation/assets")
    algo_dir = assets_dir / "algorithms"
    algo_files = ["search_utils.js", "bfs.js", "dfs.js", "greedy.js", "astar.js"]
    algo_chunks = [
        (algo_dir / name).read_text(encoding="utf-8") for name in algo_files
    ]
    js_template = (assets_dir / "live_dashboard.js").read_text(encoding="utf-8")
    js = "\n".join(algo_chunks + [js_template]).replace(
        "__PAYLOAD_B64__", json.dumps(payload_b64)
    )
    js_b64 = base64.b64encode(js.encode("utf-8")).decode("ascii")

    html_template = """
<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8" />
  <script src="https://unpkg.com/deck.gl@8.9.0/dist.min.js"></script>
  <style>
    body { margin: 0; background: #0b0b0b; }
    #layout { display: flex; flex-direction: column; height: auto; gap: 16px; }
    #deck-container { flex: 0 0 auto; position: relative; min-height: 520px; }
    #requests-panel {
      border-top: 1px solid #1f2937;
      padding: 16px 16px 12px;
      color: #e5e7eb;
      background: #0b0b0b;
      font-family: system-ui, -apple-system, sans-serif;
    }
    #requests-table-wrapper {
      max-height: 200px;
      overflow-y: auto;
      padding-right: 4px;
    }
    #fleet-table-wrapper {
      max-height: 200px;
      overflow-y: auto;
      padding-right: 4px;
      margin: 0 0 12px;
    }
    #metrics-table-wrapper {
      max-height: 220px;
      overflow-y: auto;
      padding-right: 4px;
      margin-top: 8px;
    }
    #summary-table-wrapper {
      max-height: 240px;
      overflow-y: auto;
      padding-right: 4px;
      margin-top: 8px;
    }
    #requests-title { font-weight: 600; margin-bottom: 8px; }
    #fleet-title { font-weight: 600; margin: 18px 0 8px; }
    #metrics-title { font-weight: 600; margin: 18px 0 8px; }
    #summary-title { font-weight: 600; margin: 18px 0 8px; }
    #requests-table { width: 100%%; border-collapse: collapse; font-size: 14px; }
    #fleet-table { width: 100%%; border-collapse: collapse; font-size: 14px; }
    #metrics-table { width: 100%%; border-collapse: collapse; font-size: 13px; }
    #summary-table { width: 100%%; border-collapse: collapse; font-size: 13px; }
    #requests-table thead tr { border-bottom: 1px solid #2f2f2f; text-align: left; }
    #fleet-table thead tr { border-bottom: 1px solid #2f2f2f; text-align: left; }
    #metrics-table thead tr { border-bottom: 1px solid #2f2f2f; text-align: left; }
    #summary-table thead tr { border-bottom: 1px solid #2f2f2f; text-align: left; }
    #requests-table th, #requests-table td { padding: 6px 8px; }
    #fleet-table th, #fleet-table td { padding: 6px 8px; }
    #metrics-table th, #metrics-table td { padding: 6px 8px; }
    #summary-table th, #summary-table td { padding: 6px 8px; }
    #requests-empty { opacity: 0.7; margin-top: 6px; }
    #fleet-empty { opacity: 0.7; margin-top: 6px; margin-bottom: 8px; }
    #metrics-empty { opacity: 0.7; margin-top: 6px; }
    #summary-empty { opacity: 0.7; margin-top: 6px; }
  </style>
</head>
<body>
  <div id="layout">
    <div id="deck-container"></div>
    <div id="requests-panel">
      <div id="fleet-title">Táxis ativos</div>
      <div id="fleet-table-wrapper">
        <table id="fleet-table">
          <thead>
            <tr>
              <th>ID</th>
              <th>Tipo</th>
              <th>Estado</th>
              <th>Capacidade</th>
              <th>Velocidade</th>
              <th>Autonomia</th>
              <th>Consumo</th>
              <th>Pedido</th>
              <th>Lat/Lon</th>
            </tr>
          </thead>
          <tbody id="fleet-table-body"></tbody>
        </table>
        <div id="fleet-empty">Sem táxis ativos.</div>
      </div>
      <div id="requests-title">Pedidos ativos</div>
      <div id="requests-table-wrapper">
        <table id="requests-table">
          <thead>
            <tr>
              <th>ID</th>
              <th>Prioridade</th>
              <th>Eco</th>
              <th>Passageiros</th>
              <th>Estado</th>
              <th>Pickup</th>
              <th>Dropoff</th>
              <th>Criado</th>
              <th>Tempo (s)</th>
              <th>Dist. (km)</th>
              <th>Tempo (min)</th>
              <th>Custo (€)</th>
            </tr>
          </thead>
          <tbody id="requests-table-body"></tbody>
        </table>
        <div id="requests-empty">Sem pedidos ativos.</div>
      </div>
      <div id="metrics-title">Histórico de pedidos</div>
      <div id="metrics-table-wrapper">
        <table id="metrics-table">
          <thead>
            <tr>
              <th>ID</th>
              <th>Táxi</th>
              <th>Atribuição</th>
              <th>Rota</th>
              <th>Estado</th>
              <th>Tempo até pickup (s)</th>
              <th>Km s/ passageiro</th>
              <th>Dist. (km)</th>
              <th>Tempo viagem (min)</th>
              <th>Custo (€)</th>
              <th>CO2 (kg)</th>
            </tr>
          </thead>
          <tbody id="metrics-table-body"></tbody>
        </table>
        <div id="metrics-empty">Sem pedidos concluídos.</div>
      </div>
      <div id="summary-title">Resumo por algoritmos</div>
      <div id="summary-table-wrapper">
        <table id="summary-table">
          <thead>
            <tr>
              <th>Atribuição</th>
              <th>Rota</th>
              <th>Tempo médio pickup (s)</th>
              <th>Ocupação (%%)</th>
              <th>Custos (€)</th>
              <th>CO2 (kg)</th>
              <th>Não atendidos</th>
              <th>Km s/ passageiros</th>
            </tr>
          </thead>
          <tbody id="summary-table-body"></tbody>
        </table>
        <div id="summary-empty">Sem dados agregados.</div>
      </div>
    </div>
  </div>
  <script src="data:text/javascript;base64,%(js_b64)s"></script>
</body>
</html>
""" % {"js_b64": js_b64}


    html(html_template, height=1700, scrolling=False)


if __name__ == "__main__":
    main()

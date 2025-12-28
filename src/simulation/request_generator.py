from __future__ import annotations

import json
import math
import random
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Dict, List

import streamlit as st


def _haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1 = a
    lat2, lon2 = b
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    lat1 = math.radians(lat1)
    lat2 = math.radians(lat2)
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def _select_nodes_near(
    nodes: Dict[str, dict],
    center: tuple[float, float],
    radius_km: float,
    max_nodes: int,
) -> List[str]:
    within = [
        (node_id, _haversine_km((data["lat"], data["lon"]), center))
        for node_id, data in nodes.items()
    ]
    within.sort(key=lambda item: item[1])
    filtered = [node_id for node_id, dist in within if dist <= radius_km]
    if len(filtered) < max_nodes:
        filtered = [node_id for node_id, _ in within[:max_nodes]]
    return filtered[:max_nodes]


def _build_request_candidates(
    nodes: Dict[str, dict],
    adjacency: Dict[str, List[str]],
    rng: random.Random,
) -> Dict[str, Dict[str, str]]:
    def _is_roundabout_candidate(node_id: str) -> bool:
        neighbors = adjacency.get(node_id, [])
        if len(neighbors) < 2:
            return False
        center = (nodes[node_id]["lat"], nodes[node_id]["lon"])
        close_neighbors = [
            n for n in neighbors
            if _haversine_km((nodes[n]["lat"], nodes[n]["lon"]), center) <= 0.08
        ]
        if len(close_neighbors) < 2:
            return False
        max_depth = 6
        allowed_radius = 0.12
        allowed = {
            nid for nid in nodes
            if _haversine_km((nodes[nid]["lat"], nodes[nid]["lon"]), center) <= allowed_radius
        }
        for start in close_neighbors:
            if start not in allowed:
                continue
            visited = {node_id, start}
            queue = [(start, 0)]
            while queue:
                current, depth = queue.pop(0)
                if depth >= max_depth:
                    continue
                for nxt in adjacency.get(current, []):
                    if nxt in visited or nxt not in allowed or nxt == node_id:
                        continue
                    if nxt in close_neighbors:
                        return True
                    visited.add(nxt)
                    queue.append((nxt, depth + 1))
        return False

    regions: Dict[str, List[str]] = {}
    for node_id, data in nodes.items():
        regions.setdefault(data.get("region", "Desconhecido"), []).append(node_id)

    region_counts = sorted(regions.items(), key=lambda item: len(item[1]), reverse=True)
    candidates: Dict[str, Dict[str, str]] = {}

    focal_zones = [
        ("Avenida da Liberdade", (41.5532, -8.4267), 0.8),
        ("Braga Parque", (41.5604, -8.4008), 0.9),
        ("Hospital de Braga", (41.5537, -8.4169), 0.9),
    ]

    for name, center, radius_km in focal_zones:
        picks = _select_nodes_near(nodes, center, radius_km, max_nodes=40)
        for node_id in picks:
            candidates.setdefault(
                node_id,
                {"region": nodes[node_id].get("region", "Desconhecido"), "zone": f"poi:{name}"},
            )

    for region_name, region_nodes in region_counts[:6]:
        picks = rng.sample(region_nodes, k=min(35, len(region_nodes)))
        for node_id in picks:
            candidates.setdefault(
                node_id,
                {"region": nodes[node_id].get("region", "Desconhecido"), "zone": f"freguesia:{region_name}"},
            )

    selected: Dict[str, Dict[str, str]] = {}
    blocked: set[str] = set()
    items = list(candidates.items())
    rng.shuffle(items)
    for node_id, meta in items:
        if node_id in blocked:
            continue
        if _is_roundabout_candidate(node_id):
            continue
        selected[node_id] = meta
        blocked.add(node_id)
        blocked.update(adjacency.get(node_id, []))

    return selected


@st.cache_resource
def _start_state_server(output_path: str, endpoint: str, start_port: int = 8766) -> int:
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    class RequestHandler(BaseHTTPRequestHandler):
        def _set_headers(self, status_code: int = 200) -> None:
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

        def do_OPTIONS(self) -> None:  # noqa: N802
            self._set_headers()

        def do_POST(self) -> None:  # noqa: N802
            if self.path != endpoint:
                self._set_headers(404)
                self.wfile.write(b'{"status":"not_found"}')
                return
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)
            try:
                try:
                    payload = json.loads(body.decode("utf-8"))
                    output.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
                except (json.JSONDecodeError, UnicodeDecodeError):
                    output.write_bytes(body)
                self._set_headers(200)
                self.wfile.write(b'{"status":"ok"}')
            except OSError:
                self._set_headers(500)
                self.wfile.write(b'{"status":"error"}')

        def log_message(self, _format: str, *_args) -> None:
            return

    for port in range(start_port, start_port + 20):
        try:
            httpd = HTTPServer(("127.0.0.1", port), RequestHandler)
        except OSError:
            continue
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        return port
    raise RuntimeError("Não foi possível iniciar o servidor de pedidos.")


def _start_request_server(output_path: str, start_port: int = 8766) -> int:
    return _start_state_server(output_path, "/requests", start_port)


def write_request_candidates(
    output_path: str,
    candidates: Dict[str, Dict[str, str]],
    nodes: Dict[str, dict],
) -> None:
    payload = []
    for node_id, meta in candidates.items():
        node = nodes.get(node_id)
        if not node:
            continue
        payload.append(
            {
                "id": node_id,
                "lat": node.get("lat"),
                "lon": node.get("lon"),
            }
        )
    Path(output_path).write_text(json.dumps(payload, indent=2, ensure_ascii=False))

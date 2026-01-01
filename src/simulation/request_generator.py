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
    default_center = (41.5496, -8.4200)
    focal_points = [
        (41.55187, -8.42056),
        (41.54908, -8.43388),
        (41.55720, -8.40719),
        (41.55829, -8.39801),
        (41.56874, -8.40209),
        (41.54310, -8.41824),
        (41.54181, -8.40089),
        (41.52575, -8.41677),
    ]
    focal_radius_km = 0.7
    focal_max_per_point = 12
    decay_km = 2.5
    min_weight = 0.05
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

    def _weight_for_node(node_id: str) -> float:
        node = nodes[node_id]
        dist_center = _haversine_km((node["lat"], node["lon"]), default_center)
        weight = math.exp(-dist_center / decay_km)
        if weight < min_weight:
            weight = min_weight
        min_focal = min(
            _haversine_km((node["lat"], node["lon"]), point) for point in focal_points
        )
        if min_focal <= focal_radius_km:
            boost = 1.0 + (1.5 * (1.0 - (min_focal / focal_radius_km)))
            weight *= boost
        return weight

    selected: Dict[str, Dict[str, str]] = {}
    blocked: set[str] = set()
    roundabout_cache: Dict[str, bool] = {}

    def _is_roundabout(node_id: str) -> bool:
        if node_id in roundabout_cache:
            return roundabout_cache[node_id]
        value = _is_roundabout_candidate(node_id)
        roundabout_cache[node_id] = value
        return value

    def _try_add(node_id: str, zone: str) -> bool:
        if node_id in selected or node_id in blocked:
            return False
        if _is_roundabout(node_id):
            return False
        selected[node_id] = {
            "region": nodes[node_id].get("region", "Desconhecido"),
            "zone": zone,
        }
        blocked.add(node_id)
        blocked.update(adjacency.get(node_id, []))
        return True

    for idx, point in enumerate(focal_points, start=1):
        picks = _select_nodes_near(nodes, point, focal_radius_km, max_nodes=50)
        count = 0
        for node_id in picks:
            if _try_add(node_id, f"focal:{idx}"):
                count += 1
            if count >= focal_max_per_point:
                break

    eligible = [
        node_id
        for node_id, neighbors in adjacency.items()
        if neighbors and node_id not in blocked
    ]

    max_total = max(200, int(len(eligible) * 0.03))
    max_total = min(max_total, 600)

    candidates = [(node_id, _weight_for_node(node_id)) for node_id in eligible]

    while len(selected) < max_total and candidates:
        total = sum(weight for _, weight in candidates)
        pick = rng.random() * total
        upto = 0.0
        chosen = None
        for node_id, weight in candidates:
            upto += weight
            if upto >= pick:
                chosen = node_id
                break
        if chosen is None:
            break
        if _try_add(chosen, "city"):
            blocked_neighbors = adjacency.get(chosen, [])
            if blocked_neighbors:
                candidates = [
                    (nid, wt)
                    for nid, wt in candidates
                    if nid not in blocked_neighbors and nid != chosen
                ]
            else:
                candidates = [(nid, wt) for nid, wt in candidates if nid != chosen]
        else:
            candidates = [(nid, wt) for nid, wt in candidates if nid != chosen]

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
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

        def do_OPTIONS(self) -> None:  # noqa: N802
            self._set_headers()

        def do_GET(self) -> None:  # noqa: N802
            if self.path != endpoint:
                self._set_headers(404)
                self.wfile.write(b'{"status":"not_found"}')
                return
            if not output.exists():
                self._set_headers(200)
                self.wfile.write(b'{"requests":[], "active_nodes":[]}')
                return
            try:
                content = output.read_text(encoding="utf-8")
                self._set_headers(200)
                self.wfile.write(content.encode("utf-8"))
            except (BrokenPipeError, ConnectionResetError):
                return
            except OSError:
                try:
                    self._set_headers(500)
                    self.wfile.write(b'{"status":"error"}')
                except (BrokenPipeError, ConnectionResetError):
                    return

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
            except (BrokenPipeError, ConnectionResetError):
                return
            except OSError:
                try:
                    self._set_headers(500)
                    self.wfile.write(b'{"status":"error"}')
                except (BrokenPipeError, ConnectionResetError):
                    return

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

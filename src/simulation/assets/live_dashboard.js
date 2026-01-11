    // Decode payload from base64-encoded JSON
    const payload = JSON.parse(atob(__PAYLOAD_B64__));

    const nodes = payload.nodes;
    const edges = payload.edges;
    const adjacency = payload.adjacency;
    const viewCenter = payload.center;
    const images = payload.images || {};
    const requestCandidates = payload.request_candidates || [];
    const fuelStations = payload.fuel_stations || [];
    const requestCfg = payload.requests_cfg || {};
    const requestsPort = payload.requests_port || 8766;
    const fleetPort = payload.fleet_port || 8776;
    const trafficPort = payload.traffic_port || 8786;
    const requestsEndpoint = `http://127.0.0.1:${requestsPort}/requests`;
    const fleetEndpoint = `http://127.0.0.1:${fleetPort}/fleet`;
    const trafficEndpoint = `http://127.0.0.1:${trafficPort}/traffic`;
    let fleet = payload.vehicles;
    let running = Boolean(payload.running);
    let speedMult = Number(payload.speed) || 1.0;
    let consumptionMult = Number(payload.consumption_mult) || 1.0;
    const fleetStatic = {};
    fleet.forEach(v => {
      fleetStatic[v.id] = {
        autonomy_max: v.autonomy_max,
        initial_autonomy: v.initial_autonomy,
        base_consumption: v.base_consumption,
        consumption_cost: v.consumption_cost
      };
      delete v.autonomy_max;
      delete v.initial_autonomy;
      delete v.base_consumption;
      delete v.consumption_cost;
    });

    const nodeLookup = {};
    nodes.forEach(function(n) { nodeLookup[n.id] = n; });

    function formatDuration(ms) {
      const totalSeconds = Math.max(0, Math.round(ms / 1000));
      const minutes = Math.floor(totalSeconds / 60);
      const seconds = totalSeconds % 60;
      return `${minutes}m ${String(seconds).padStart(2, '0')}s`;
    }

    const edgeSpeed = {};
    const edgeLength = {};
    const defaultSpeedKph = 30;
    let trafficVersion = 0;
    edges.forEach(function(e) {
      if (!e || !e.source || !e.target) return;
      const key = `${e.source}->${e.target}`;
      const speed = Number(e.speed_kph);
      edgeSpeed[key] = Number.isFinite(speed) ? speed : defaultSpeedKph;
      const len = Number(e.length_km);
      edgeLength[key] = Number.isFinite(len) ? len * 1000 : null;
    });

    function refreshTraffic() {
      fetch(trafficEndpoint)
        .then(resp => resp.ok ? resp.json() : null)
        .then(data => {
          if (!data || !Array.isArray(data.edges)) return;
          data.edges.forEach(edge => {
            const key = edge.key || `${edge.source}->${edge.target}`;
            if (!key) return;
            const speed = Number(edge.speed_kph);
            if (Number.isFinite(speed)) {
              edgeSpeed[key] = speed;
            }
            const len = Number(edge.length_km);
            if (Number.isFinite(len)) {
              edgeLength[key] = len * 1000;
            }
          });
        })
        .catch(function() { return; });
    }

    refreshTraffic();
    setInterval(refreshTraffic, 2000);

    function averageCostPerKm() {
      const values = Object.values(fleetStatic)
        .map(info => Number(info.consumption_cost))
        .filter(v => Number.isFinite(v));
      if (!values.length) return 0.2;
      const total = values.reduce((acc, val) => acc + val, 0);
      return total / values.length;
    }

    const routeCache = new Map();

    function computeRouteInfo(pickup, dropoff) {
      if (searchAlgorithm === 'Nenhum') {
        return null;
      }
      const costPerKm = averageCostPerKm();
      const cacheKey = `${searchAlgorithm}:${pickup}->${dropoff}`;
      const cached = routeCache.get(cacheKey);
      const shouldRepath = !cached
        || (searchAlgorithm === 'A*' && cached.trafficVersion !== trafficVersion);
      let path = cached ? cached.path : [];
      if (shouldRepath) {
        if (searchAlgorithm === 'BFS') {
          path = bfsPath(pickup, dropoff);
        } else if (searchAlgorithm === 'DFS') {
          path = dfsPath(pickup, dropoff);
        } else {
          path = astarPath(pickup, dropoff, costPerKm);
        }
      }
      const summary = summarizePath(path, costPerKm);
      const info = {
        path: path,
        distanceKm: summary ? summary.distanceKm : null,
        timeMin: summary ? summary.timeMin : null,
        cost: summary ? summary.cost : null,
        trafficVersion: trafficVersion
      };
      routeCache.set(cacheKey, info);
      return info;
    }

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
          const lat = info.object.lat != null ? Number(info.object.lat).toFixed(5) : '—';
          const lon = info.object.lon != null ? Number(info.object.lon).toFixed(5) : '—';
          return {
            html: `<b>ID:</b> ${info.object.id}<br>` +
              `<b>Freguesia:</b> ${info.object.region}<br>` +
              `<b>Lat/Lon:</b> ${lat}, ${lon}`
          };
        }
        if (info.layer && info.layer.id === 'requests-active') {
          const pickup = (info.object.pickup_lat != null && info.object.pickup_lon != null)
            ? `${info.object.pickup_lat.toFixed(5)}, ${info.object.pickup_lon.toFixed(5)}`
            : '—';
          const dropoff = (info.object.dropoff_lat != null && info.object.dropoff_lon != null)
            ? `${info.object.dropoff_lat.toFixed(5)}, ${info.object.dropoff_lon.toFixed(5)}`
            : '—';
          const req = info.object.request_id ? requestIndex[info.object.request_id] : null;
          const status = req ? req.status : 'pending';
          const priority = req && req.priority ? req.priority : 'normal';
          let elapsedMs = null;
          if (req) {
            if (status === 'ongoing') {
              elapsedMs = Date.now() - (req.pickup_at || req.created_at || Date.now());
            } else {
              elapsedMs = Date.now() - (req.created_at || Date.now());
            }
          }
          const elapsed = elapsedMs != null ? formatDuration(elapsedMs) : '—';
          return {
            html: `<b>Pedido:</b> ${info.object.request_id}<br>` +
              `<b>Prioridade:</b> ${priority}<br>` +
              `<b>Estado:</b> ${status}<br>` +
              `<b>Tempo:</b> ${elapsed}<br>` +
              `<b>Pickup:</b> ${pickup}<br>` +
              `<b>Dropoff:</b> ${dropoff}`
          };
        }
        if (info.layer && info.layer.id && info.layer.id.startsWith('fleet')) {
          const req = info.object.request_id ? info.object.request_id : '—';
          const capacity = info.object.capacity != null ? info.object.capacity : '—';
          const speed = info.object.current_speed_kph != null
            ? `${Number(info.object.current_speed_kph).toFixed(1)} km/h`
            : '—';
          const autonomy = info.object.current_autonomy != null
            ? Number(info.object.current_autonomy).toFixed(2)
            : '—';
          const consumption = info.object.consumption != null
            ? Number(info.object.consumption).toFixed(3)
            : '—';
          return {
            html: `<b>Táxi:</b> ${info.object.id}<br>` +
              `<b>Tipo:</b> ${info.object.type}<br>` +
              `<b>Capacidade:</b> ${capacity}<br>` +
              `<b>Velocidade:</b> ${speed}<br>` +
              `<b>Autonomia:</b> ${autonomy}<br>` +
              `<b>Consumo:</b> ${consumption}<br>` +
              `<b>Pedido:</b> ${req}`
          };
        }
        return null;
      }
    });

    const minInterval = Math.max(1, Number(requestCfg.min_interval || 10));
    const maxInterval = Math.min(60, Number(requestCfg.max_interval || 30));
    const expirySeconds = Math.max(5, Number(requestCfg.expiry_seconds || 300));
    const maxActive = Math.max(1, Number(requestCfg.max_active || 20));
    const acceptDelayMinMs = 1500;
    const acceptDelayMaxMs = 6000;

    const requestState = {};
    requestCandidates.forEach(function(item) {
      requestState[item.id] = {
        active: false,
        request_id: null,
        type: null,
        priority: null,
        region: item.region,
        zone: item.zone,
        created_at: null
      };
    });

    const candidateWeights = new Map();
    function computeCandidateWeights() {
      const radiusMeters = 600;
      requestCandidates.forEach(item => {
        const baseNode = nodeLookup[item.id];
        if (!baseNode) {
          candidateWeights.set(item.id, 1);
          return;
        }
        let density = 0;
        requestCandidates.forEach(other => {
          if (other.id === item.id) return;
          const otherNode = nodeLookup[other.id];
          if (!otherNode) return;
          if (distanceMeters(baseNode.lat, baseNode.lon, otherNode.lat, otherNode.lon) <= radiusMeters) {
            density += 1;
          }
        });
        let weight = Math.max(1, density);
        if (item.zone && String(item.zone).startsWith('focal')) {
          weight *= 2.0;
        }
        candidateWeights.set(item.id, weight);
      });
    }
    computeCandidateWeights();

    const requestsTableBody = document.getElementById('requests-table-body');
    const requestsEmpty = document.getElementById('requests-empty');
    const fleetTableBody = document.getElementById('fleet-table-body');
    const fleetEmpty = document.getElementById('fleet-empty');
    const requestsTitle = document.getElementById('requests-title');
    if (requestsTitle) {
      requestsTitle.textContent = 'Pedidos ativos';
    }

    function formatElapsed(ms) {
      const total = Math.max(0, Math.round(ms / 1000));
      return total.toFixed(1);
    }

    function formatNumber(value, decimals) {
      if (value == null || Number.isNaN(value)) return '—';
      return Number(value).toFixed(decimals);
    }

    function formatTime(ts) {
      if (!ts) return '—';
      return new Date(ts).toLocaleTimeString();
    }

    function renderRequestsTable(rows) {
      if (!requestsTableBody || !requestsEmpty) return;
      requestsTableBody.innerHTML = '';
      if (!rows.length) {
        requestsEmpty.style.display = 'block';
        return;
      }
      requestsEmpty.style.display = 'none';
      rows.forEach(row => {
        const tr = document.createElement('tr');
        tr.innerHTML =
          `<td>${row.id}</td>` +
          `<td>${row.priority}</td>` +
          `<td>${row.status}</td>` +
          `<td>${row.pickup}</td>` +
          `<td>${row.dropoff}</td>` +
          `<td>${row.created}</td>` +
          `<td>${row.elapsed}</td>` +
          `<td>${row.distance}</td>` +
          `<td>${row.time}</td>` +
          `<td>${row.cost}</td>`;
        requestsTableBody.appendChild(tr);
      });
    }

    function refreshRequestsTable() {
      const now = Date.now();
      const rows = requests
        .filter(req => req.status !== 'expired')
        .map(req => {
          let elapsed = now - (req.created_at || now);
          if (req.status === 'ongoing' && req.pickup_at) {
            elapsed = now - req.pickup_at;
          } else if (req.status === 'completed') {
            const end = req.completed_at || now;
            const start = req.pickup_at || req.created_at || end;
            elapsed = end - start;
          }
          const pickupNode = nodeLookup[req.pickup];
          const dropoffNode = nodeLookup[req.dropoff];
          const pickupLabel = pickupNode
            ? `${pickupNode.lat.toFixed(5)}, ${pickupNode.lon.toFixed(5)}`
            : '—';
          const dropoffLabel = dropoffNode
            ? `${dropoffNode.lat.toFixed(5)}, ${dropoffNode.lon.toFixed(5)}`
            : '—';
          const routeInfo = req.request_id ? requestPaths[req.request_id] : null;
          return {
            id: req.request_id || '—',
            priority: req.priority || 'normal',
            status: req.status || 'pending',
            pickup: pickupLabel,
            dropoff: dropoffLabel,
            created: formatTime(req.created_at),
            elapsed: formatElapsed(elapsed),
            distance: routeInfo && routeInfo.distance_km != null
              ? formatNumber(routeInfo.distance_km, 2)
              : '—',
            time: routeInfo && routeInfo.time_min != null
              ? formatNumber(routeInfo.time_min, 1)
              : '—',
            cost: routeInfo && routeInfo.cost != null
              ? formatNumber(routeInfo.cost, 2)
              : '—'
          };
        });
      renderRequestsTable(rows);
    }

    function renderFleetTable(rows) {
      if (!fleetTableBody || !fleetEmpty) return;
      fleetTableBody.innerHTML = '';
      if (!rows.length) {
        fleetEmpty.style.display = 'block';
        return;
      }
      fleetEmpty.style.display = 'none';
      rows.forEach(row => {
        const tr = document.createElement('tr');
        tr.innerHTML =
          `<td>${row.id}</td>` +
          `<td>${row.type}</td>` +
          `<td>${row.capacity}</td>` +
          `<td>${row.speed}</td>` +
          `<td>${row.autonomy}</td>` +
          `<td>${row.consumption}</td>` +
          `<td>${row.request}</td>` +
          `<td>${row.location}</td>`;
        fleetTableBody.appendChild(tr);
      });
    }

    let lastFleetTableUpdate = 0;
    function refreshFleetTable(force) {
      const now = Date.now();
      if (!force && now - lastFleetTableUpdate < 1000) return;
      lastFleetTableUpdate = now;
      const rows = fleet.map(taxi => ({
        id: taxi.id || '—',
        type: taxi.type || '—',
        capacity: taxi.capacity != null ? taxi.capacity : '—',
        speed: taxi.current_speed_kph != null ? `${formatNumber(taxi.current_speed_kph, 1)} km/h` : '—',
        autonomy: taxi.current_autonomy != null ? formatNumber(taxi.current_autonomy, 2) : '—',
        consumption: taxi.consumption != null ? formatNumber(taxi.consumption, 3) : '—',
        request: taxi.request_id || '—',
        location: (taxi.lat != null && taxi.lon != null)
          ? `${formatNumber(taxi.lat, 5)}, ${formatNumber(taxi.lon, 5)}`
          : '—'
      }));
      renderFleetTable(rows);
    }

    function syncActiveNodesFromRequests() {
      activeNodes = new Set();
      Object.keys(requestState).forEach(id => {
        requestState[id].active = false;
        requestState[id].request_id = null;
        requestState[id].type = null;
        requestState[id].priority = null;
        requestState[id].created_at = null;
      });
      requests.forEach(req => {
        updateRequestStatus(req);
        if (req.status === 'expired' || req.status === 'completed') return;
        const priority = req.priority || 'normal';
        if (!req.pickup_done) {
          const st = requestState[req.pickup];
          if (st) {
            st.active = true;
            st.request_id = req.request_id;
            st.type = 'pick-up';
            st.priority = priority;
            st.created_at = req.created_at;
            activeNodes.add(req.pickup);
          }
        }
        if (!req.dropoff_done && req.status !== 'pending') {
          const st = requestState[req.dropoff];
          if (st) {
            st.active = true;
            st.request_id = req.request_id;
            st.type = 'drop off';
            st.priority = priority;
            st.created_at = req.created_at;
            activeNodes.add(req.dropoff);
          }
        }
      });
    }

    function syncStateFromServer() {
      fetch(requestsEndpoint)
        .then(resp => resp.ok ? resp.json() : null)
        .then(data => {
          if (!data || !Array.isArray(data.requests)) return;
          requests = data.requests;
          requestIndex = {};
          requests.forEach(r => { requestIndex[r.request_id] = r; });
          syncActiveNodesFromRequests();
          refreshRequestsTable();
        })
        .catch(function() { return; });

      fetch(fleetEndpoint)
        .then(resp => resp.ok ? resp.json() : null)
        .then(data => {
          if (!data || !Array.isArray(data.vehicles)) return;
          updateServerFleetSnapshot(data.vehicles);
          const ts = Number(data.timestamp) || 0;
          if (ts && ts <= lastFleetTimestamp) {
            return;
          }
          lastFleetTimestamp = ts || lastFleetTimestamp;
          const fleetById = new Map();
          fleet.forEach(f => fleetById.set(f.id, f));
          const merged = [];
          data.vehicles.forEach(v => {
            const existing = fleetById.get(v.id);
            const base = existing ? Object.assign({}, existing) : {};
            const prevRoute = existing ? existing.route || [] : [];
            base.id = v.id;
            base.type = v.type;
            base.capacity = v.capacity;
            base.min_autonomy = v.min_autonomy != null ? v.min_autonomy : base.min_autonomy;
            base.occupied = Boolean(v.occupied);
            base.request_id = v.request_id || null;
            base.state = v.state || (v.occupied ? 'occupied' : (v.request_id ? 'assigned' : 'idle'));
            base.route = v.route || base.route || [];
            base.route_to_pickup = v.route_to_pickup || base.route_to_pickup || [];
            base.route_to_dropoff = v.route_to_dropoff || base.route_to_dropoff || [];
            base.route_phase = v.route_phase || base.route_phase || null;
            base.route_index = v.route_index != null ? v.route_index : (base.route_index || 0);
            base.current_speed_kph = v.current_speed_kph != null ? v.current_speed_kph : base.current_speed_kph;
            base.current_autonomy = v.current_autonomy != null ? v.current_autonomy : base.current_autonomy;
            base.consumption = v.consumption != null ? v.consumption : base.consumption;
            base.speed = v.speed != null ? v.speed : base.speed;
            const hasNewRoute = Array.isArray(v.route) && v.route.length >= 2;
            const routeChanged = hasNewRoute && (
              !Array.isArray(prevRoute) ||
              prevRoute.length !== v.route.length ||
              v.route.some((nodeId, idx) => prevRoute[idx] !== nodeId)
            );
            // Reset posicionamento se for um veículo novo ou recebeu rota nova.
            if (!existing || routeChanged) {
              if (hasNewRoute) {
                base.current = v.route[0];
                // choose first target different from current
                const nextIdx = v.route.findIndex(n => n !== base.current);
                const tgtIdx = nextIdx >= 0 ? nextIdx : 1;
                base.target = v.route[tgtIdx] || v.route[1] || null;
                base.route_index = 0;
                base.progress = 0;
                const startNode = nodeLookup[base.current];
                const nextNode = base.target ? nodeLookup[base.target] : null;
                if (startNode && nextNode) {
                  base.lon = startNode.lon + (nextNode.lon - startNode.lon) * base.progress;
                  base.lat = startNode.lat + (nextNode.lat - startNode.lat) * base.progress;
                } else {
                  base.lon = startNode ? startNode.lon : v.lon;
                  base.lat = startNode ? startNode.lat : v.lat;
                }
              } else {
                base.lon = v.lon != null ? v.lon : base.lon;
                base.lat = v.lat != null ? v.lat : base.lat;
                base.current = v.current || base.current;
                base.target = v.target || base.target;
                base.previous = v.previous || base.previous;
                base.progress = v.progress != null ? v.progress : (base.progress || 0);
              }
            }
            merged.push(base);
          });
          fleet = merged;
          reconcileAssignments();
          refreshFleetTable(true);
          updateTaxiLayers();
        })
        .catch(function() { return; });
    }

    syncStateFromServer();
    setInterval(syncStateFromServer, 2000);

    fleet.forEach(v => {
      if (!v.request_id) v.request_id = null;
      if (typeof v.occupied !== 'boolean') v.occupied = false;
      if (v.capacity == null) v.capacity = null;
      if (v.current_speed_kph == null) v.current_speed_kph = null;
      const staticInfo = fleetStatic[v.id] || {};
      if (staticInfo.base_consumption == null) {
        staticInfo.base_consumption = (v.type === 'elétrico' || v.type === 'electric') ? 0.18 : 0.09;
      }
      if (staticInfo.consumption_cost == null) {
        staticInfo.consumption_cost = (v.type === 'elétrico' || v.type === 'electric') ? 0.12 : 0.25;
      }
      if (staticInfo.autonomy_max == null) {
        staticInfo.autonomy_max = (v.type === 'elétrico' || v.type === 'electric') ? 60 : 50;
      }
      if (staticInfo.initial_autonomy == null) {
        staticInfo.initial_autonomy = staticInfo.autonomy_max;
      }
      fleetStatic[v.id] = staticInfo;
      if (v.current_autonomy == null) {
        v.current_autonomy = staticInfo.initial_autonomy;
      }
      if (v.consumption == null) {
        v.consumption = staticInfo.base_consumption;
      }
      if (v.prev_speed_kph == null) {
        v.prev_speed_kph = v.current_speed_kph || 0;
      }
    });

    const SIM_CONSUMPTION_SCALE = 35;
    const GLOBAL_CONSUMPTION_MULT = consumptionMult;

    let requests = [];
    let requestIndex = {};
    let activeNodes = new Set();
    let requestCounter = 0;
    let lastPersist = 0;
    const requestPaths = {};
    let lastRequestPathPersist = 0;
    const serverFleetSnapshot = new Map();

    function refreshRequestPaths() {
      fetch(requestPathsEndpoint)
        .then(resp => resp.ok ? resp.json() : null)
        .then(data => {
          if (!data || !Array.isArray(data.requests)) return;
          data.requests.forEach(entry => {
            if (entry && entry.request_id) {
              requestPaths[entry.request_id] = entry;
            }
          });
        })
        .catch(function() { return; });
    }
    const pickupRadiusMeters = 25;

    function persistRequests(force) {
      const now = Date.now();
      if (!force && now - lastPersist < 1000) return;
      lastPersist = now;
      const activeNodesPayload = [];
      requestCandidates.forEach(function(item) {
        const state = requestState[item.id];
        if (!state || !state.active || !state.request_id) return;
        const node = nodeLookup[item.id];
        if (!node) return;
        activeNodesPayload.push({
          node_id: item.id,
          request_id: state.request_id,
          type: state.type,
          lat: node.lat,
          lon: node.lon,
          created_at: state.created_at
        });
      });
      const payload = {
        timestamp: now,
        requests: requests,
        active_nodes: activeNodesPayload
      };
      fetch(requestsEndpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }).catch(function() { return; });
    }

    function persistRequestPaths(force) {
      const now = Date.now();
      if (!force && now - lastRequestPathPersist < 1000) return;
      lastRequestPathPersist = now;
      const entries = Object.values(requestPaths);
      if (!entries.length) return;
      const payload = {
        timestamp: now,
        algorithm: searchAlgorithm,
        requests: entries
      };
      fetch(requestPathsEndpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }).catch(function() { return; });
    }

    function storeRequestPath(req) {
      if (!req || !req.request_id) return;
      refreshRequestPaths();
    }

    function updateServerFleetSnapshot(vehicles) {
      if (!Array.isArray(vehicles)) return;
      serverFleetSnapshot.clear();
      vehicles.forEach(v => {
        if (v && v.id) {
          serverFleetSnapshot.set(v.id, v);
        }
      });
    }

    function reconcileAssignments() {
      const assignedByTaxi = new Map();
      requests.forEach(req => {
        if (!req || !req.request_id || !req.assigned_to) return;
        if (req.status === 'expired' || req.status === 'completed') return;
        assignedByTaxi.set(req.assigned_to, req);
      });

      fleet.forEach(taxi => {
        const req = assignedByTaxi.get(taxi.id);
        if (req) {
          taxi.request_id = req.request_id;
          taxi.state = 'assigned';
          if (taxi.occupied == null) {
            taxi.occupied = false;
          }
          if (!req.pickup_done) {
            ensureRouteToPickup(taxi, req);
          } else {
            ensureRouteToDropoff(taxi, req);
          }
          const server = serverFleetSnapshot.get(taxi.id);
          if (server) {
            if ((!Array.isArray(taxi.route) || taxi.route.length < 2)
              && Array.isArray(server.route) && server.route.length >= 2) {
              taxi.route = server.route.slice();
            }
            if ((!Array.isArray(taxi.route_to_pickup) || taxi.route_to_pickup.length < 2)
              && Array.isArray(server.route_to_pickup) && server.route_to_pickup.length >= 2) {
              taxi.route_to_pickup = server.route_to_pickup.slice();
            }
            if ((!Array.isArray(taxi.route_to_dropoff) || taxi.route_to_dropoff.length < 2)
              && Array.isArray(server.route_to_dropoff) && server.route_to_dropoff.length >= 2) {
              taxi.route_to_dropoff = server.route_to_dropoff.slice();
            }
            if (taxi.route_phase == null && server.route_phase != null) {
              taxi.route_phase = server.route_phase;
            }
            if (taxi.route_index == null && server.route_index != null) {
              taxi.route_index = server.route_index;
            }
          }
        } else if (taxi.request_id) {
          const localReq = requestIndex[taxi.request_id];
          if (!localReq || localReq.status === 'completed' || localReq.status === 'expired') {
            taxi.request_id = null;
            taxi.state = 'idle';
          }
        }
      });
    }

    let lastFleetPersist = 0;
    function persistFleet(force) {
      const now = Date.now();
      if (!force && now - lastFleetPersist < 1000) return;
      lastFleetPersist = now;
      reconcileAssignments();
      const fleetPayload = fleet.map(v => ({
        id: v.id,
        type: v.type,
        capacity: v.capacity,
        min_autonomy: v.min_autonomy,
        occupied: Boolean(v.occupied),
        request_id: v.request_id,
        state: v.state || (v.occupied ? 'occupied' : (v.request_id ? 'assigned' : 'idle')),
        route: v.route || [],
        route_to_pickup: v.route_to_pickup || [],
        route_to_dropoff: v.route_to_dropoff || [],
        route_phase: v.route_phase || null,
        route_index: v.route_index || 0,
        current_speed_kph: v.current_speed_kph,
        current_autonomy: v.current_autonomy != null
          ? v.current_autonomy
          : ((fleetStatic[v.id] || {}).initial_autonomy ?? (fleetStatic[v.id] || {}).autonomy_max ?? null),
        consumption: v.consumption != null
          ? v.consumption
          : ((fleetStatic[v.id] || {}).base_consumption ?? null),
        lon: v.lon,
        lat: v.lat,
        current: v.current,
        target: v.target,
        previous: v.previous,
        progress: v.progress,
        speed: v.speed
      }));
      const payload = {
        timestamp: now,
        vehicles: fleetPayload
      };
      fetch(fleetEndpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }).catch(function() { return; });
    }

    function activeRequestCount() {
      return requests.filter(req => req.status !== 'completed' && req.status !== 'expired').length;
    }

    function updateRequestStatus(req) {
      if (req.status === 'expired') {
        req.expired_at = req.expired_at || Date.now();
        return;
      }
      if (req.pickup_done && req.dropoff_done) {
        req.status = 'completed';
        req.completed_at = req.completed_at || Date.now();
      } else if (req.pickup_done) {
        req.status = 'ongoing';
      } else if (req.status === 'assigned') {
        req.status = 'assigned';
      } else {
        req.status = 'pending';
      }
    }

    function createRequest() {
      if (activeRequestCount() >= maxActive) return;
      const available = requestCandidates.filter(item => !activeNodes.has(item.id));
      if (available.length < 2) return;
      function weightedPick(list) {
        let total = 0;
        list.forEach(item => {
          total += candidateWeights.get(item.id) || 1;
        });
        let pick = Math.random() * total;
        for (let i = 0; i < list.length; i++) {
          pick -= candidateWeights.get(list[i].id) || 1;
          if (pick <= 0) return list[i];
        }
        return list[list.length - 1];
      }
      const pickup = weightedPick(available);
      const remaining = available.filter(item => item.id !== pickup.id);
      const dropoff = weightedPick(remaining);
      requestCounter += 1;
      const requestId = `REQ-${String(requestCounter).padStart(4, '0')}`;
      const now = Date.now();
      const priority = Math.random() < (1 / 4) ? 'premium' : 'normal';

      requestState[pickup.id].active = true;
      requestState[pickup.id].request_id = requestId;
      requestState[pickup.id].type = 'pick-up';
      requestState[pickup.id].priority = priority;
      requestState[pickup.id].created_at = now;

      requestState[dropoff.id].active = true;
      requestState[dropoff.id].request_id = requestId;
      requestState[dropoff.id].type = 'drop off';
      requestState[dropoff.id].priority = priority;
      requestState[dropoff.id].created_at = now;

      activeNodes.add(pickup.id);
      activeNodes.add(dropoff.id);
      const req = {
        request_id: requestId,
        pickup: pickup.id,
        dropoff: dropoff.id,
        priority: priority,
        created_at: now,
        status: 'pending',
        pickup_done: false,
        dropoff_done: false,
        completed_at: null,
        pickup_at: null
      };
      requests.push(req);
      requestIndex[requestId] = req;
      persistRequests(true);
      persistFleet(false);
    }

    function expireRequests() {
      const now = Date.now();
      let changed = false;
      requests.forEach(req => {
        if (req.status !== 'pending' && req.status !== 'assigned') return;
        const expired = now - req.created_at >= expirySeconds * 1000;
        if (expired) {
          changed = true;
          [req.pickup, req.dropoff].forEach(nodeId => {
            if (requestState[nodeId] && requestState[nodeId].request_id === req.request_id) {
              requestState[nodeId].active = false;
              requestState[nodeId].request_id = null;
              requestState[nodeId].type = null;
              requestState[nodeId].priority = null;
              requestState[nodeId].created_at = null;
              activeNodes.delete(nodeId);
            }
          });
          req.pickup_done = true;
          req.dropoff_done = true;
          req.status = 'expired';
          req.expired_at = req.expired_at || now;
          updateRequestStatus(req);
        }
      });
      if (changed) {
        persistRequests(true);
        persistFleet(false);
      }
    }

    function scheduleNextRequest() {
      if (!running) return;
      expireRequests();
      createRequest();
      persistRequests(false);
      persistFleet(false);
      const delay = (minInterval + Math.random() * (maxInterval - minInterval)) * 1000;
      setTimeout(scheduleNextRequest, delay);
    }

    scheduleNextRequest();
    refreshRequestPaths();
    setInterval(refreshRequestPaths, 1000);
    refreshRequestsTable();
    setInterval(refreshRequestsTable, 1000);
    refreshFleetTable(true);
    setInterval(refreshFleetTable, 1000);

    const edgesLayer = new deck.PathLayer({
      id: 'edges',
      data: edges,
      getPath: d => d.path,
      getColor: [120, 152, 200],
      widthMinPixels: 1.5
    });

    const nodesLayer = new deck.ScatterplotLayer({
      id: 'nodes',
      data: nodes,
      getPosition: d => [d.lon, d.lat],
      getFillColor: d => d.color,
      getRadius: 3,
      radiusMinPixels: 1.5,
      pickable: true
    });

    const stationIcons = {
      fuel: { url: images.gas_station, width: 512, height: 512, anchorY: 512 },
      charge: { url: images.charge_station, width: 512, height: 512, anchorY: 512 }
    };
    const fuelStationsLayer = new deck.IconLayer({
      id: 'fuel-stations',
      data: fuelStations,
      getPosition: d => [d.lon, d.lat],
      getIcon: d => stationIcons[d.type] || stationIcons.fuel,
      sizeUnits: 'pixels',
      getSize: 24,
      sizeMinPixels: 16,
      sizeMaxPixels: 28,
      pickable: true
    });

    const requestIcons = {
      pickup_active: { url: images.pickup_active, width: 441, height: 427, anchorY: 213 },
      pickup_active_premium: { url: images.pickup_active_premium, width: 441, height: 427, anchorY: 213 },
      pickup_inactive: { url: images.pickup_inactive, width: 440, height: 426, anchorY: 213 },
      dropoff_active: { url: images.dropoff_active, width: 442, height: 429, anchorY: 214 },
      dropoff_active_premium: { url: images.dropoff_active_premium, width: 442, height: 429, anchorY: 214 }
    };
    const requestIconFallback =
      requestIcons.pickup_active || requestIcons.pickup_inactive || requestIcons.dropoff_active;

    function buildRequestLayers() {
      const inactive = [];
      const active = [];
      requestCandidates.forEach(function(item) {
        const state = requestState[item.id];
        if (!state) return;
        let iconKey = null;
        let isActive = false;
        if (state.active) {
          if (state.type === 'pick-up') {
            iconKey = state.priority === 'premium' ? 'pickup_active_premium' : 'pickup_active';
            isActive = true;
          } else if (state.type === 'drop off') {
            iconKey = state.priority === 'premium' ? 'dropoff_active_premium' : 'dropoff_active';
            isActive = true;
          }
        } else {
          iconKey = 'pickup_inactive';
        }
        if (!iconKey) return;
        const node = nodeLookup[item.id];
        if (!node) return;
        const entry = {
          id: item.id,
          lon: node.lon,
          lat: node.lat,
          icon: iconKey,
          request_id: state.request_id,
          type: state.type,
          size: state.active ? 24 : 16
        };
        if (isActive && state.request_id && requestIndex[state.request_id]) {
          const req = requestIndex[state.request_id];
          const pickupNode = nodeLookup[req.pickup];
          const dropoffNode = nodeLookup[req.dropoff];
          if (pickupNode) {
            entry.pickup_lat = pickupNode.lat;
            entry.pickup_lon = pickupNode.lon;
          }
          if (dropoffNode) {
            entry.dropoff_lat = dropoffNode.lat;
            entry.dropoff_lon = dropoffNode.lon;
          }
        }
        if (isActive) {
          active.push(entry);
        } else {
          inactive.push(entry);
        }
      });

      const inactiveLayer = new deck.IconLayer({
        id: 'requests-inactive',
        data: inactive,
        getPosition: d => [d.lon, d.lat],
        getIcon: d => requestIcons[d.icon] || requestIconFallback,
        sizeUnits: 'pixels',
        getSize: d => d.size,
        sizeMinPixels: 12,
        sizeMaxPixels: 24,
        pickable: true
      });
      const activeLayer = new deck.IconLayer({
        id: 'requests-active',
        data: active,
        getPosition: d => [d.lon, d.lat],
        getIcon: d => requestIcons[d.icon] || requestIconFallback,
        sizeUnits: 'pixels',
        getSize: d => d.size,
        sizeMinPixels: 16,
        sizeMaxPixels: 32,
        pickable: true
      });
      return [inactiveLayer, activeLayer];
    }

    // ---- "Custom" Taxi layer: IconLayer + TextLayer together ----
    function createTaxiLayers(data, images) {
      function isElectric(taxi) {
        return taxi.type === "elétrico" || taxi.type === "electric";
      }
      function iconForTaxi(taxi) {
        if (taxi.occupied) {
          return isElectric(taxi)
            ? (images.electric_full || images.electric)
            : (images.combustion_full || images.combustion);
        }
        return isElectric(taxi) ? images.electric : images.combustion;
      }
      const iconLayer = new deck.IconLayer({
        id: 'fleet-icons',
        data: data,
        getPosition: d => [d.lon, d.lat],
        // per-datum icon using data URL (see IconLayer getIcon with url) :contentReference[oaicite:1]{index=1}
        getIcon: d => ({
          url: iconForTaxi(d),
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
      layers: [edgesLayer, nodesLayer, fuelStationsLayer].concat(buildRequestLayers(), taxiLayers)
    });

    const connectedNodes = nodes
      .map(n => n.id)
      .filter(id => (adjacency[id] || []).length > 0);

    function pickFallbackNode() {
      if (!connectedNodes.length) return null;
      return connectedNodes[Math.floor(Math.random() * connectedNodes.length)];
    }

    function chooseNext(current, previous) {
      const neighbors = adjacency[current] || [];
      if (!neighbors.length) return null;
      const filtered = neighbors.filter(n => n !== previous);
      const choices = filtered.length ? filtered : neighbors;
      const idx = Math.floor(Math.random() * choices.length);
      return choices[idx];
    }

    function isElectricTaxi(taxi) {
      const raw = (taxi.type || '').toLowerCase();
      return raw.startsWith('el') || raw.includes('electric');
    }

    function belowMinAutonomy(taxi) {
      const minAutonomy = taxi.min_autonomy;
      const current = taxi.current_autonomy;
      if (minAutonomy == null || current == null) return false;
      return current < minAutonomy;
    }

    function pickNearestStation(taxi) {
      if (!Array.isArray(fuelStations) || !fuelStations.length) return null;
      const targetType = isElectricTaxi(taxi) ? 'charge' : 'fuel';
      let candidates = fuelStations.filter(station => station && station.type === targetType);
      if (!candidates.length) {
        candidates = fuelStations.filter(station => station);
      }
      if (!candidates.length) return null;
      const baseNode = taxi.current ? nodeLookup[taxi.current] : null;
      const baseLat = taxi.lat != null ? taxi.lat : (baseNode ? baseNode.lat : null);
      const baseLon = taxi.lon != null ? taxi.lon : (baseNode ? baseNode.lon : null);
      if (baseLat == null || baseLon == null) {
        return candidates[0];
      }
      let best = candidates[0];
      let bestDist = Infinity;
      candidates.forEach(station => {
        const dist = distanceMeters(baseLat, baseLon, station.lat, station.lon);
        if (dist < bestDist) {
          bestDist = dist;
          best = station;
        }
      });
      return best;
    }

    function ensureRefuelRoute(taxi) {
      if (!belowMinAutonomy(taxi)) {
        if (taxi.state === 'refuel') taxi.state = null;
        if (taxi.route_phase === 'refuel') taxi.route_phase = null;
        taxi.refuel_target_id = null;
        return;
      }
      const state = taxi.state || (taxi.occupied ? 'occupied' : (taxi.request_id ? 'assigned' : 'idle'));
      if (state !== 'idle' && state !== 'refuel') return;
      if (taxi.request_id || taxi.waiting_for_route) return;
      const station = pickNearestStation(taxi);
      if (!station) return;
      const targetId = String(station.id);
      const hasRoute = Array.isArray(taxi.route) && taxi.route.length >= 2;
      if (taxi.refuel_target_id === targetId && hasRoute && !taxi.route_done) {
        taxi.state = 'refuel';
        taxi.route_phase = 'refuel';
        return;
      }
      const src = taxi.current;
      if (!src || !nodeLookup[src]) return;
      let path = null;
      if (searchAlgorithm !== 'Nenhum') {
        const info = computeRouteInfo(src, targetId);
        path = info && info.path;
      }
      if (!Array.isArray(path) || path.length < 2) {
        if (src === targetId) {
          taxi.route = [];
          taxi.target = null;
          taxi.route_done = true;
          taxi.route_phase = 'refuel';
          taxi.refuel_target_id = targetId;
          taxi.state = 'refuel';
          return;
        }
        path = [src, targetId];
      }
      taxi.route = path;
      taxi.route_index = 0;
      taxi.target = path[1];
      taxi.route_phase = 'refuel';
      taxi.route_done = false;
      taxi.refuel_target_id = targetId;
      taxi.state = 'refuel';
    }

    function advanceVehicle(vehicle, dt) {
      if (!vehicle.current || !nodeLookup[vehicle.current]) {
        const fallback = pickFallbackNode();
        if (!fallback) return;
        vehicle.current = fallback;
        vehicle.previous = null;
        vehicle.target = null;
        vehicle.progress = 0;
      }

      const neighbors = adjacency[vehicle.current] || [];
      if (!neighbors.length) {
        const fallback = pickFallbackNode();
        if (!fallback) return;
        vehicle.current = fallback;
        vehicle.previous = null;
        vehicle.target = null;
        vehicle.progress = 0;
        const node = nodeLookup[vehicle.current];
        if (node) {
          vehicle.lon = node.lon;
          vehicle.lat = node.lat;
        }
        return;
      }

      if (vehicle.speed_factor == null) {
        const base = typeof vehicle.speed === 'number' ? vehicle.speed : 0.5;
        vehicle.speed_factor = 0.8 + Math.max(0, Math.min(1, base)) * 0.6;
      }

      let hasRoute = Array.isArray(vehicle.route) && vehicle.route.length >= 2;
      if (hasRoute) {
        vehicle.route_done = false;
        if (vehicle.route_index == null) vehicle.route_index = 0;
        if (!vehicle.current || vehicle.route[vehicle.route_index] !== vehicle.current) {
          const currentIndex = vehicle.route.indexOf(vehicle.current);
          if (currentIndex >= 0) {
            vehicle.route_index = currentIndex;
          } else {
            vehicle.current = vehicle.route[0];
            vehicle.route_index = 0;
            const node = nodeLookup[vehicle.current];
            if (node) {
              vehicle.lon = node.lon;
              vehicle.lat = node.lat;
            }
          }
          vehicle.progress = 0;
          vehicle.target = null;
        }
        let nextIdx = vehicle.route_index + 1;
        while (nextIdx < vehicle.route.length && vehicle.route[nextIdx] === vehicle.current) {
          nextIdx += 1;
        }
        if (nextIdx >= vehicle.route.length) {
          vehicle.route = [];
          vehicle.target = null;
          vehicle.route_done = true;
        } else {
          vehicle.target = vehicle.route[nextIdx];
          vehicle.route_index = nextIdx - 1;
        }
      } else {
        if (!vehicle.target || !nodeLookup[vehicle.target]) {
          vehicle.target = chooseNext(vehicle.current, vehicle.previous);
          vehicle.progress = 0;
        }
      }

      const start = nodeLookup[vehicle.current];
      const end = vehicle.target ? nodeLookup[vehicle.target] : null;
      if (!start || !end) return;

      const key = `${vehicle.current}->${vehicle.target}`;
      const speedKph = edgeSpeed[key] || defaultSpeedKph;
      let lengthM = edgeLength[key] || distanceMeters(start.lat, start.lon, end.lat, end.lon);
      if (!Number.isFinite(lengthM) || lengthM <= 0) {
        lengthM = distanceMeters(start.lat, start.lon, end.lat, end.lon);
      }
      const speedMps = (speedKph * speedMult * (vehicle.speed_factor || 1)) / 3.6;
      vehicle.current_speed_kph = speedKph * speedMult * (vehicle.speed_factor || 1);
      let delta = 0;
      if (lengthM > 0 && speedMps > 0) {
        delta = (speedMps * dt) / lengthM;
      } else {
        // avoid stalling on zero-length edges
        delta = 1e-3;
      }
      vehicle.progress += delta;

      const distanceKm = (vehicle.current_speed_kph * dt) / 3600.0;
      updateEnergy(vehicle, distanceKm);

      while (vehicle.target && vehicle.progress >= 1) {
        vehicle.previous = vehicle.current;
        vehicle.current = vehicle.target;
        vehicle.progress -= 1;
        hasRoute = Array.isArray(vehicle.route) && vehicle.route.length >= 2;
        if (hasRoute) {
          vehicle.route_index = Math.min(vehicle.route_index + 1, vehicle.route.length - 1);
          if (vehicle.route_index >= vehicle.route.length - 1) {
            vehicle.route = [];
            vehicle.target = null;
            vehicle.route_done = true;
          } else {
            vehicle.target = vehicle.route[vehicle.route_index + 1];
          }
        } else {
          vehicle.target = chooseNext(vehicle.current, vehicle.previous);
          if (!vehicle.target || !nodeLookup[vehicle.target]) break;
        }
      }

      const nextStart = nodeLookup[vehicle.current];
      const nextEnd = vehicle.target ? nodeLookup[vehicle.target] : null;
      if (nextStart && nextEnd) {
        const t = Math.max(0, Math.min(1, vehicle.progress));
        vehicle.lon = nextStart.lon + (nextEnd.lon - nextStart.lon) * t;
        vehicle.lat = nextStart.lat + (nextEnd.lat - nextStart.lat) * t;
      } else if (nextStart) {
        vehicle.lon = nextStart.lon;
        vehicle.lat = nextStart.lat;
      }
    }

    function updateEnergy(vehicle, distanceKm) {
      if (!distanceKm || distanceKm <= 0) {
        vehicle.prev_speed_kph = vehicle.current_speed_kph || vehicle.prev_speed_kph || 0;
        return;
      }
      const staticInfo = fleetStatic[vehicle.id] || {};
      let base = Number(staticInfo.base_consumption) || 0.1;
      base *= GLOBAL_CONSUMPTION_MULT;
      const speed = vehicle.current_speed_kph || 0;
      const prev = vehicle.prev_speed_kph || speed;
      const deltaSpeed = Math.abs(speed - prev);
      let factor = 1.0;

      if (vehicle.type === 'elétrico' || vehicle.type === 'electric') {
        factor = 0.7 + Math.min(speed, 120) / 120 * 0.9;
      } else {
        if (speed < 20) {
          factor += ((20 - speed) / 20) * 0.6;
        }
        if (speed >= 50 && speed <= 70) {
          factor -= 0.2 * (1 - Math.abs(speed - 60) / 10);
        }
        factor += Math.min(deltaSpeed / 30, 1) * 0.4;
      }

      factor = Math.max(0.5, factor);
      vehicle.consumption = base * factor;
      const scaled = vehicle.consumption * SIM_CONSUMPTION_SCALE;
      const fallbackAutonomy = staticInfo.initial_autonomy != null ? staticInfo.initial_autonomy : staticInfo.autonomy_max;
      const current = vehicle.current_autonomy != null ? vehicle.current_autonomy : fallbackAutonomy;
      vehicle.current_autonomy = Math.max(0, current - scaled * distanceKm);
      vehicle.prev_speed_kph = speed;
    }

    function toRad(deg) {
      return deg * Math.PI / 180;
    }

    function distanceMeters(lat1, lon1, lat2, lon2) {
      const r = 6371000;
      const dLat = toRad(lat2 - lat1);
      const dLon = toRad(lon2 - lon1);
      const a = Math.sin(dLat / 2) ** 2 +
        Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;
      return 2 * r * Math.asin(Math.sqrt(a));
    }

    function routeReadyForRequest(reqId) {
      return searchAlgorithm === 'Nenhum' || Boolean(requestPaths[reqId]);
    }

    function holdTaxiForRoute(taxi, nodeId, reqId) {
      taxi.waiting_for_route = true;
      taxi.waiting_request_id = reqId;
      taxi.waiting_pickup_id = nodeId;
      taxi.request_id = reqId;
      taxi.occupied = true;
      taxi.current = nodeId;
      taxi.previous = null;
      taxi.target = null;
      taxi.progress = 0;
      const node = nodeLookup[nodeId];
      if (node) {
        taxi.lon = node.lon;
        taxi.lat = node.lat;
      }
    }

    function finalizePickup(taxi, nodeId, reqId) {
      const req = requestIndex[reqId];
      if (!req) return;
      taxi.waiting_for_route = false;
      taxi.waiting_request_id = null;
      taxi.waiting_pickup_id = null;
      taxi.request_id = reqId;
      taxi.occupied = true;
      requestState[nodeId].active = false;
      requestState[nodeId].request_id = null;
      requestState[nodeId].type = null;
      requestState[nodeId].priority = null;
      requestState[nodeId].created_at = null;
      activeNodes.delete(nodeId);
      req.pickup_done = true;
      req.pickup_at = req.pickup_at || Date.now();
      updateRequestStatus(req);
      persistRequests(true);
    }

    function ensureRouteToPickup(taxi, req) {
      if (!req || !req.pickup) return;
      const hasRoute = Array.isArray(taxi.route) && taxi.route.length >= 2;
      const endsAtPickup = hasRoute && taxi.route[taxi.route.length - 1] === req.pickup;
      if (endsAtPickup) return;
      const start = taxi.current || req.pickup;
      const routeInfo = computeRouteInfo(start, req.pickup);
      if (routeInfo && Array.isArray(routeInfo.path) && routeInfo.path.length >= 2) {
        taxi.route = routeInfo.path.slice();
        taxi.route_phase = 'pickup';
        taxi.route_index = 0;
        taxi.target = null;
        taxi.progress = 0;
        syncTaxiToRoute(taxi);
        return;
      }
      if (Array.isArray(taxi.route_to_pickup) && taxi.route_to_pickup.length >= 2) {
        taxi.route = taxi.route_to_pickup.slice();
        taxi.route_phase = 'pickup';
        taxi.route_index = 0;
        taxi.target = null;
        taxi.progress = 0;
        syncTaxiToRoute(taxi);
      }
    }

    function ensureRouteToDropoff(taxi, req) {
      if (!req || !req.dropoff) return;
      const hasRoute = Array.isArray(taxi.route) && taxi.route.length >= 2;
      const endsAtDropoff = hasRoute && taxi.route[taxi.route.length - 1] === req.dropoff;
      if (endsAtDropoff) return;
      const routePath = requestPaths[req.request_id]
        ? requestPaths[req.request_id].path
        : null;
      if (Array.isArray(routePath) && routePath.length >= 2 && routePath[0] === req.pickup) {
        taxi.route = routePath.slice();
      } else {
        const routeInfo = computeRouteInfo(req.pickup, req.dropoff);
        if (routeInfo && Array.isArray(routeInfo.path) && routeInfo.path.length >= 2) {
          taxi.route = routeInfo.path.slice();
        } else if (Array.isArray(taxi.route_to_dropoff) && taxi.route_to_dropoff.length >= 2) {
          taxi.route = taxi.route_to_dropoff.slice();
        }
      }
      taxi.route_phase = 'dropoff';
      taxi.route_index = 0;
      taxi.target = null;
      taxi.progress = 0;
      syncTaxiToRoute(taxi);
    }

    function syncTaxiToRoute(taxi) {
      if (!Array.isArray(taxi.route) || taxi.route.length < 2) return;
      const routeStart = taxi.route[0];
      const currentIndex = taxi.route.indexOf(taxi.current);
      if (currentIndex === -1) {
        taxi.current = routeStart;
        taxi.route_index = 0;
        taxi.progress = 0;
        taxi.target = null;
        const node = nodeLookup[routeStart];
        if (node) {
          taxi.lon = node.lon;
          taxi.lat = node.lat;
        }
        return;
      }
      if (taxi.route_index == null || taxi.route[taxi.route_index] !== taxi.current) {
        taxi.route_index = currentIndex;
        taxi.progress = 0;
        taxi.target = null;
      }
    }

    function handleTaxiRequests() {
      const activePickup = [];
      const activeDropoff = [];
      Object.keys(requestState).forEach(nodeId => {
        const state = requestState[nodeId];
        if (!state || !state.active) return;
        if (state.type === 'pick-up') {
          activePickup.push(nodeId);
        } else if (state.type === 'drop off') {
          activeDropoff.push(nodeId);
        }
      });

      fleet.forEach(taxi => {
        if (!taxi.request_id) return;

        const req = requestIndex[taxi.request_id];
        if (!req) {
          taxi.request_id = null;
          taxi.occupied = false;
          return;
        }

        if (!req.pickup_done) {
          ensureRouteToPickup(taxi, req);
          const pickupNode = nodeLookup[req.pickup];
          if (pickupNode
            && distanceMeters(taxi.lat, taxi.lon, pickupNode.lat, pickupNode.lon) <= pickupRadiusMeters) {
            finalizePickup(taxi, req.pickup, req.request_id);
            ensureRouteToDropoff(taxi, req);
            return;
          }
          return;
        }

        const nodeId = req.dropoff;
        const state = requestState[nodeId];
        if (!state || !state.active || state.type !== 'drop off') return;
        const node = nodeLookup[nodeId];
        if (!node) return;
        if (distanceMeters(taxi.lat, taxi.lon, node.lat, node.lon) <= pickupRadiusMeters) {
          requestState[nodeId].active = false;
          requestState[nodeId].request_id = null;
          requestState[nodeId].type = null;
          requestState[nodeId].priority = null;
          requestState[nodeId].created_at = null;
          activeNodes.delete(nodeId);
          taxi.request_id = null;
          taxi.occupied = false;
          req.dropoff_done = true;
          updateRequestStatus(req);
          persistRequests(true);
        }
      });
    }

    function updateTaxiLayers() {
      const fresh = fleet.map(v => Object.assign({}, v));
      taxiLayers = createTaxiLayers(fresh, images);
      deckgl.setProps({
        layers: [edgesLayer, nodesLayer, fuelStationsLayer].concat(buildRequestLayers(), taxiLayers)
      });
      refreshFleetTable(false);
    }

    function step(dt) {
      if (!running) return;
      processRequestAcceptances();
      fleet.forEach(v => ensureRefuelRoute(v));
      fleet.forEach(v => advanceVehicle(v, dt));
      handleTaxiRequests();
      persistFleet(false);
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
  

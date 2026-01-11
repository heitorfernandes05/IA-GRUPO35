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
    const searchAlgorithm = payload.search_algorithm || 'A*';
    const requestsPort = payload.requests_port || 8766;
    const fleetPort = payload.fleet_port || 8776;
    const trafficPort = payload.traffic_port || 8786;
    const requestPathsPort = payload.request_paths_port || 8796;
    const summaryMetricsPort = payload.summary_metrics_port || 8806;
    const requestsEndpoint = `http://127.0.0.1:${requestsPort}/requests`;
    const fleetEndpoint = `http://127.0.0.1:${fleetPort}/fleet`;
    const trafficEndpoint = `http://127.0.0.1:${trafficPort}/traffic`;
    const requestPathsEndpoint = `http://127.0.0.1:${requestPathsPort}/request_paths`;
    const summaryMetricsEndpoint = `http://127.0.0.1:${summaryMetricsPort}/summary_metrics`;
    let fleet = payload.vehicles;
    let running = Boolean(payload.running);
    let speedMult = Number(payload.speed) || 1.0;
    let consumptionMult = Number(payload.consumption_mult) || 1.0;
    const assignmentAlgorithm = payload.assignment_algorithm || 'greedy';
    const assignmentAlgorithms = payload.assignment_algorithms || ['greedy', 'astar'];
    const routeAlgorithms = payload.route_algorithms || ['A*', 'BFS', 'DFS'];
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
          trafficVersion += 1;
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

    function computePickupRouteInfo(start, pickup) {
      const costPerKm = averageCostPerKm();
      const cacheKey = `pickup:${start}->${pickup}`;
      const cached = routeCache.get(cacheKey);
      const shouldRepath = !cached || cached.trafficVersion !== trafficVersion;
      let path = cached ? cached.path : [];
      if (shouldRepath) {
        path = astarPath(start, pickup, costPerKm);
      }
      const info = {
        path: path,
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
    const metricsTableBody = document.getElementById('metrics-table-body');
    const metricsEmpty = document.getElementById('metrics-empty');
    const summaryTableBody = document.getElementById('summary-table-body');
    const summaryEmpty = document.getElementById('summary-empty');

    function formatElapsed(ms) {
      const total = Math.max(0, Math.round(ms / 1000));
      return total.toFixed(1);
    }

    function formatNumber(value, decimals) {
      if (value == null || Number.isNaN(value)) return '—';
      return Number(value).toFixed(decimals);
    }

    function formatPercent(value, decimals) {
      if (value == null || Number.isNaN(value)) return '—';
      return `${Number(value).toFixed(decimals)}%`;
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
          `<td>${row.eco}</td>` +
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
        .filter(req => req.status === 'pending' || req.status === 'ongoing' || req.status === 'assigned')
        .map(req => {
          const elapsed = req.status === 'ongoing' && req.pickup_at
            ? now - req.pickup_at
            : now - (req.created_at || now);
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
            eco: req.eco ? 'sim' : 'nao',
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

    function renderMetricsTable(rows) {
      if (!metricsTableBody || !metricsEmpty) return;
      metricsTableBody.innerHTML = '';
      if (!rows.length) {
        metricsEmpty.style.display = 'block';
        return;
      }
      metricsEmpty.style.display = 'none';
      rows.forEach(row => {
        const tr = document.createElement('tr');
        tr.innerHTML =
          `<td>${row.id}</td>` +
          `<td>${row.taxi}</td>` +
          `<td>${row.assignment}</td>` +
          `<td>${row.route}</td>` +
          `<td>${row.status}</td>` +
          `<td>${row.pickupTime}</td>` +
          `<td>${row.deadhead}</td>` +
          `<td>${row.distance}</td>` +
          `<td>${row.tripTime}</td>` +
          `<td>${row.cost}</td>` +
          `<td>${row.co2}</td>`;
        metricsTableBody.appendChild(tr);
      });
    }

    function refreshMetricsTable() {
      const rows = requestMetrics
        .filter(entry => entry.status !== 'expired')
        .slice()
        .sort((a, b) => {
          const ta = a.completed_at || a.expired_at || 0;
          const tb = b.completed_at || b.expired_at || 0;
          return tb - ta;
        })
        .map(entry => {
          const pickupSec = entry.pickup_sec != null
            ? entry.pickup_sec
            : entry.response_sec;
          let tripTimeMin = entry.trip_time_min;
          if (tripTimeMin == null && entry.pickup_at && entry.completed_at) {
            tripTimeMin = (entry.completed_at - entry.pickup_at) / 60000;
          }
          return {
            id: entry.request_id || '—',
            taxi: entry.taxi_id || '—',
            assignment: entry.assignment_algorithm || '—',
            route: entry.route_algorithm || '—',
            status: entry.status || '—',
            pickupTime: pickupSec != null ? formatElapsed(pickupSec * 1000) : '—',
            deadhead: entry.deadhead_km != null ? formatNumber(entry.deadhead_km, 2) : '—',
            distance: entry.distance_km != null ? formatNumber(entry.distance_km, 2) : '—',
            tripTime: tripTimeMin != null ? formatNumber(tripTimeMin, 1) : '—',
            cost: entry.cost_eur != null ? formatNumber(entry.cost_eur, 2) : '—',
            co2: entry.co2_kg != null ? formatNumber(entry.co2_kg, 2) : '—'
          };
        });
      renderMetricsTable(rows);
    }

    function renderSummaryTable(rows) {
      if (!summaryTableBody || !summaryEmpty) return;
      summaryTableBody.innerHTML = '';
      if (!rows.length) {
        summaryEmpty.style.display = 'block';
        return;
      }
      summaryEmpty.style.display = 'none';
      rows.forEach(row => {
        const tr = document.createElement('tr');
        tr.innerHTML =
          `<td>${row.assignment}</td>` +
          `<td>${row.route}</td>` +
          `<td>${row.avgPickup}</td>` +
          `<td>${row.occupancy}</td>` +
          `<td>${row.cost}</td>` +
          `<td>${row.co2}</td>` +
          `<td>${row.unserved}</td>` +
          `<td>${row.deadhead}</td>`;
        summaryTableBody.appendChild(tr);
      });
    }

    function refreshSummaryTable() {
      const rows = [];
      assignmentAlgorithms.forEach(assignAlgo => {
        routeAlgorithms.forEach(routeAlgo => {
          const entry = getSummaryEntry(assignAlgo, routeAlgo);
          const avgPickup = entry.completed > 0
            ? entry.pickup_sec_total / entry.completed
            : null;
          const pickupMinTotal = entry.pickup_sec_total / 60;
          const denom = entry.trip_time_min_total + pickupMinTotal;
          const occupancy = denom > 0 ? (entry.trip_time_min_total / denom) * 100 : null;
          rows.push({
            assignment: entry.assignment,
            route: entry.route,
            avgPickup: avgPickup != null ? formatElapsed(avgPickup * 1000) : '—',
            occupancy: occupancy != null ? formatPercent(occupancy, 1) : '—',
            cost: formatNumber(entry.cost_total, 2),
            co2: formatNumber(entry.co2_total, 2),
            unserved: entry.expired,
            deadhead: formatNumber(entry.deadhead_km_total, 2)
          });
        });
      });
      renderSummaryTable(rows);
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
          `<td>${row.state}</td>` +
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
      const assignedByTaxi = buildAssignedByTaxi();
      fleet.forEach(taxi => normalizeTaxiState(taxi));
      const rows = fleet.map(taxi => {
        const reqId = taxi.request_id || assignedByTaxi.get(String(taxi.id)) || null;
        const stateRaw = taxi.state || (reqId ? 'assigned' : 'idle');
        let stateLabel = stateRaw;
        if (stateRaw === 'assigned' && reqId) {
          stateLabel = `assigned (${reqId})`;
        } else if (stateRaw === 'occupied' && reqId) {
          stateLabel = `occupied (${reqId})`;
        }
        return {
          id: taxi.id || '—',
          type: taxi.type || '—',
          state: stateLabel,
          capacity: taxi.capacity != null ? taxi.capacity : '—',
          speed: taxi.current_speed_kph != null ? `${formatNumber(taxi.current_speed_kph, 1)} km/h` : '—',
          autonomy: taxi.current_autonomy != null ? formatNumber(taxi.current_autonomy, 2) : '—',
          consumption: taxi.consumption != null ? formatNumber(taxi.consumption, 3) : '—',
          request: reqId || '—',
          location: (taxi.lat != null && taxi.lon != null)
            ? `${formatNumber(taxi.lat, 5)}, ${formatNumber(taxi.lon, 5)}`
            : '—'
        };
      });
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
          requests.forEach(r => {
            if (r.eco == null) r.eco = false;
            if (!r.assignment_algorithm) r.assignment_algorithm = assignmentAlgorithm;
            if (!r.route_algorithm) r.route_algorithm = searchAlgorithm;
            requestIndex[r.request_id] = r;
          });
          syncActiveNodesFromRequests();
          let updatedRoutes = false;
          requests.forEach(req => {
            if (!Array.isArray(req.route_to_dropoff) || req.route_to_dropoff.length < 2) {
              attachRequestRoute(req);
              if (Array.isArray(req.route_to_dropoff) && req.route_to_dropoff.length >= 2) {
                updatedRoutes = true;
              }
            }
          });
          if (updatedRoutes) {
            persistRequests(true);
          }
          applyAssignedRequestsToFleet();
          refreshRequestsTable();
          refreshMetricsTable();
          refreshSummaryTable();
        })
        .catch(function() { return; });

      fetch(fleetEndpoint)
        .then(resp => resp.ok ? resp.json() : null)
        .then(data => {
          if (!data || !Array.isArray(data.vehicles)) return;
          const ts = Number(data.timestamp) || 0;
          if (ts && ts <= lastFleetTimestamp) {
            return;
          }
          lastFleetTimestamp = ts || lastFleetTimestamp;
          const fleetById = new Map();
          fleet.forEach(f => fleetById.set(f.id, f));
          const merged = [];
          data.vehicles.forEach(v => {
            if (v.autonomy_max != null || v.initial_autonomy != null || v.base_consumption != null || v.consumption_cost != null) {
              const staticInfo = fleetStatic[v.id] || {};
              if (v.autonomy_max != null) staticInfo.autonomy_max = v.autonomy_max;
              if (v.initial_autonomy != null) staticInfo.initial_autonomy = v.initial_autonomy;
              if (v.base_consumption != null) staticInfo.base_consumption = v.base_consumption;
              if (v.consumption_cost != null) staticInfo.consumption_cost = v.consumption_cost;
              fleetStatic[v.id] = staticInfo;
            }
            const existing = fleetById.get(v.id);
            const base = existing ? Object.assign({}, existing) : {};
            const prevRoute = existing ? existing.route || [] : [];
            base.id = v.id;
            base.type = v.type;
            base.capacity = v.capacity;
            base.min_autonomy = v.min_autonomy != null ? v.min_autonomy : base.min_autonomy;
            base.request_id = v.request_id || null;
            if (v.state) {
              base.state = v.state;
            }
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
            normalizeTaxiState(base);
            merged.push(base);
          });
          fleet = merged;
          applyAssignedRequestsToFleet();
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
      if (v.capacity == null) v.capacity = null;
      if (v.current_speed_kph == null) v.current_speed_kph = null;
      if (v.min_autonomy == null) {
        v.min_autonomy = isElectricTaxi(v) ? 40 : 35;
      }
      const staticInfo = fleetStatic[v.id] || {};
      if (staticInfo.base_consumption == null) {
        staticInfo.base_consumption = (v.type === 'elétrico' || v.type === 'electric') ? 0.12 : 0.06;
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
      normalizeTaxiState(v);
    });

    const SIM_CONSUMPTION_SCALE = 35;
    const GLOBAL_CONSUMPTION_MULT = consumptionMult;

    let requests = [];
    let requestIndex = {};
    let activeNodes = new Set();
    let requestCounter = 0;
    let lastPersist = 0;
    const requestPaths = {};
    const requestMetrics = [];
    const requestMetricsIndex = {};
    const summaryMetrics = {};
    let lastRequestPathPersist = 0;
    let lastSummaryPersist = 0;
    const arrivalRadiusMeters = 8;
    const arrivalProgressThreshold = 0.98;

    function hasArrivedAtNode(vehicle, nodeId) {
      if (!vehicle || nodeId == null) return false;
      const key = String(nodeId);
      const node = nodeLookup[key];
      if (!node) return false;
      if (vehicle.current != null && String(vehicle.current) === key) return true;
      if (vehicle.target != null && String(vehicle.target) === key) {
        const progress = typeof vehicle.progress === 'number' ? vehicle.progress : 0;
        if (progress >= arrivalProgressThreshold) return true;
        if (vehicle.lat != null && vehicle.lon != null) {
          const dist = distanceMeters(vehicle.lat, vehicle.lon, node.lat, node.lon);
          return dist <= arrivalRadiusMeters;
        }
      }
      return false;
    }

    function normalizeTaxiState(taxi) {
      if (!taxi) return;
      if (Object.prototype.hasOwnProperty.call(taxi, 'occupied')) {
        delete taxi.occupied;
      }
      const hasState = taxi.state != null && taxi.state !== '';
      if (hasState) {
        if (taxi.state === 'assigned') {
          if (!taxi.request_id) {
            taxi.state = 'idle';
          }
          return;
        }
        if (taxi.state === 'idle') {
          if (taxi.request_id) {
            taxi.state = 'assigned';
          }
          return;
        }
        return;
      }
      if (taxi.route_phase === 'refuel') {
        taxi.state = 'refuel';
        return;
      }
      if (taxi.route_phase === 'dropoff') {
        taxi.state = 'occupied';
        return;
      }
      if (taxi.route_phase === 'pickup') {
        taxi.state = 'assigned';
        return;
      }
      if (taxi.request_id) {
        taxi.state = 'assigned';
        return;
      }
      taxi.state = 'idle';
    }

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

    function loadRequestPaths() {
      fetch(requestPathsEndpoint)
        .then(resp => resp.ok ? resp.json() : null)
        .then(data => {
          if (!data || !Array.isArray(data.requests)) return;
          data.requests.forEach(entry => {
            if (!entry || !entry.request_id) return;
            if (!requestPaths[entry.request_id]) {
              requestPaths[entry.request_id] = entry;
            }
          });
          refreshRequestsTable();
          refreshMetricsTable();
        })
        .catch(function() { return; });
    }

    function persistSummaryMetrics(force) {
      const now = Date.now();
      if (!force && now - lastSummaryPersist < 1000) return;
      lastSummaryPersist = now;
      const entries = Object.values(summaryMetrics);
      if (!entries.length) return;
      const payload = {
        timestamp: now,
        summaries: entries
      };
      fetch(summaryMetricsEndpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }).catch(function() { return; });
    }

    function loadSummaryMetrics() {
      fetch(summaryMetricsEndpoint)
        .then(resp => resp.ok ? resp.json() : null)
        .then(data => {
          const entries = data && Array.isArray(data.summaries) ? data.summaries : [];
          entries.forEach(entry => {
            if (!entry || !entry.assignment || !entry.route) return;
            const key = `${entry.assignment}::${entry.route}`;
            summaryMetrics[key] = {
              assignment: entry.assignment,
              route: entry.route,
              completed: Number(entry.completed) || 0,
              expired: Number(entry.expired) || 0,
              pickup_sec_total: Number(entry.pickup_sec_total) || 0,
              trip_time_min_total: Number(entry.trip_time_min_total) || 0,
              deadhead_km_total: Number(entry.deadhead_km_total) || 0,
              cost_total: Number(entry.cost_total) || 0,
              co2_total: Number(entry.co2_total) || 0
            };
          });
          refreshSummaryTable();
        })
        .catch(function() { return; });
    }

    function getTaxiTypeById(taxiId) {
      if (!taxiId) return null;
      const match = fleet.find(v => String(v.id) === String(taxiId));
      return match ? match.type : null;
    }

    function getCostPerKmForTaxi(taxiId) {
      if (!taxiId) return averageCostPerKm();
      const info = fleetStatic[taxiId] || {};
      const value = Number(info.consumption_cost);
      return Number.isFinite(value) ? value : averageCostPerKm();
    }

    function estimateCO2Kg(taxiId, distanceKm) {
      if (!Number.isFinite(distanceKm)) return null;
      const type = (getTaxiTypeById(taxiId) || '').toLowerCase();
      const isElectric = type.startsWith('el') || type === 'electric';
      const factor = isElectric ? 0.0 : 0.21;
      return distanceKm * factor;
    }

    function getSummaryEntry(assignment, route) {
      const key = `${assignment}::${route}`;
      if (!summaryMetrics[key]) {
        summaryMetrics[key] = {
          assignment: assignment,
          route: route,
          completed: 0,
          expired: 0,
          pickup_sec_total: 0,
          trip_time_min_total: 0,
          deadhead_km_total: 0,
          cost_total: 0,
          co2_total: 0
        };
      }
      return summaryMetrics[key];
    }

    function updateSummaryMetrics(record) {
      const assignment = record.assignment_algorithm || assignmentAlgorithm;
      const route = record.route_algorithm || searchAlgorithm;
      const entry = getSummaryEntry(assignment, route);
      if (record.status === 'expired') {
        entry.expired += 1;
        persistSummaryMetrics(true);
        return;
      }
      if (record.status !== 'completed') return;
      entry.completed += 1;
      if (Number.isFinite(record.pickup_sec)) {
        entry.pickup_sec_total += record.pickup_sec;
      }
      if (Number.isFinite(record.trip_time_min)) {
        entry.trip_time_min_total += record.trip_time_min;
      }
      if (Number.isFinite(record.deadhead_km)) {
        entry.deadhead_km_total += record.deadhead_km;
      }
      if (Number.isFinite(record.cost_eur)) {
        entry.cost_total += record.cost_eur;
      }
      if (Number.isFinite(record.co2_kg)) {
        entry.co2_total += record.co2_kg;
      }
      persistSummaryMetrics(true);
    }

    function recordRequestMetric(req) {
      if (!req || !req.request_id) return;
      if (requestMetricsIndex[req.request_id]) return;
      if (req.status !== 'completed' && req.status !== 'expired') return;
      const routeInfo = requestPaths[req.request_id] || {};
      const tripKm = Number.isFinite(Number(routeInfo.distance_km)) ? Number(routeInfo.distance_km) : null;
      const deadheadKm = Number.isFinite(Number(req.deadhead_km)) ? Number(req.deadhead_km) : null;
      const hasKm = tripKm != null || deadheadKm != null;
      const totalKm = hasKm ? (tripKm || 0) + (deadheadKm || 0) : null;
      const taxiId = req.assigned_to || null;
      const costPerKm = getCostPerKmForTaxi(taxiId);
      const costEur = totalKm != null ? totalKm * costPerKm : null;
      const pickupSec = (req.pickup_at && req.created_at)
        ? (req.pickup_at - req.created_at) / 1000
        : null;
      const tripTimeMin = (req.pickup_at && req.completed_at)
        ? (req.completed_at - req.pickup_at) / 60000
        : null;
      const routeAlgo = req.route_algorithm || routeInfo.algorithm || searchAlgorithm;
      const assignmentAlgo = req.assignment_algorithm || assignmentAlgorithm;
      const completedAt = req.completed_at || req.expired_at || Date.now();
      const record = {
        request_id: req.request_id,
        taxi_id: taxiId,
        assignment_algorithm: assignmentAlgo,
        route_algorithm: routeAlgo,
        status: req.status,
        created_at: req.created_at,
        pickup_at: req.pickup_at,
        completed_at: req.completed_at,
        expired_at: req.expired_at,
        pickup_sec: pickupSec,
        deadhead_km: deadheadKm,
        distance_km: tripKm,
        trip_time_min: tripTimeMin,
        cost_eur: costEur,
        co2_kg: estimateCO2Kg(taxiId, totalKm),
        recorded_at: completedAt
      };
      requestMetricsIndex[req.request_id] = record;
      requestMetrics.push(record);
      updateSummaryMetrics(record);
    }

    function storeRequestPath(req) {
      if (!req || !req.request_id) return;
      if (requestPaths[req.request_id]) return;
      const routeInfo = computeRouteInfo(req.pickup, req.dropoff);
      if (!routeInfo) return;
      requestPaths[req.request_id] = {
        request_id: req.request_id,
        algorithm: searchAlgorithm,
        pickup: req.pickup,
        dropoff: req.dropoff,
        path: routeInfo.path || [],
        distance_km: routeInfo.distanceKm,
        time_min: routeInfo.timeMin,
        cost: routeInfo.cost,
        computed_at: Date.now()
      };
      persistRequestPaths(true);
    }

    let lastFleetPersist = 0;
    function persistFleet(force) {
      const now = Date.now();
      if (!force && now - lastFleetPersist < 1000) return;
      lastFleetPersist = now;
      const assignedByTaxi = buildAssignedByTaxi();
      const fleetPayload = fleet.map(v => {
        const resolvedReqId = v.request_id || assignedByTaxi.get(String(v.id)) || null;
        if (!v.request_id && resolvedReqId) {
          v.request_id = resolvedReqId;
        }
        normalizeTaxiState(v);
        const staticInfo = fleetStatic[v.id] || {};
        return {
          id: v.id,
          type: v.type,
          capacity: v.capacity,
          min_autonomy: v.min_autonomy,
          autonomy_max: staticInfo.autonomy_max,
          initial_autonomy: staticInfo.initial_autonomy,
          base_consumption: staticInfo.base_consumption,
          consumption_cost: staticInfo.consumption_cost,
          request_id: resolvedReqId,
          state: v.state || (resolvedReqId ? 'assigned' : 'idle'),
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
        };
      });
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
      } else if (req.pickup_done || req.accepted) {
        req.status = 'ongoing';
      } else if (req.status === 'assigned') {
        req.status = 'assigned';
      } else {
        req.status = 'pending';
      }
    }

    function attachRequestRoute(req) {
      if (!req || !req.request_id) return;
      if (Array.isArray(req.route_to_dropoff) && req.route_to_dropoff.length >= 2) return;
      const routeInfo = computeRouteInfo(req.pickup, req.dropoff);
      if (!routeInfo || !Array.isArray(routeInfo.path) || routeInfo.path.length < 2) return;
      req.route_to_dropoff = routeInfo.path;
      req.route_distance_km = routeInfo.distanceKm;
      req.route_time_min = routeInfo.timeMin;
      req.route_cost = routeInfo.cost;
      req.route_algorithm = searchAlgorithm;
      requestPaths[req.request_id] = {
        request_id: req.request_id,
        algorithm: searchAlgorithm,
        pickup: req.pickup,
        dropoff: req.dropoff,
        path: routeInfo.path || [],
        distance_km: routeInfo.distanceKm,
        time_min: routeInfo.timeMin,
        cost: routeInfo.cost,
        computed_at: Date.now()
      };
      persistRequestPaths(true);
    }

    function ensurePickupRoute(taxi, req) {
      if (!taxi || !req) return;
      if (req.pickup_done) return;
      const hasRoute = Array.isArray(taxi.route) && taxi.route.length >= 2;
      if (hasRoute && taxi.route_phase === 'pickup') return;
      const src = taxi.current;
      const pickup = req.pickup;
      if (!src || !nodeLookup[src] || !pickup || !nodeLookup[pickup]) return;
      let path = null;
      const storedPickup = Array.isArray(taxi.route_to_pickup) && taxi.route_to_pickup.length >= 2
        ? taxi.route_to_pickup
        : null;
      if (storedPickup && String(storedPickup[0]) === String(src)) {
        path = storedPickup;
      } else {
        const info = computePickupRouteInfo(src, pickup);
        path = info && info.path;
      }
      if (!Array.isArray(path) || path.length < 2) {
        if (String(src) === String(pickup)) {
          taxi.route = [];
          taxi.route_phase = 'pickup';
          taxi.route_done = true;
          return;
        }
        path = [src, pickup];
      }
      taxi.route = path;
      taxi.route_to_pickup = path;
      taxi.route_phase = 'pickup';
      taxi.route_index = 0;
      taxi.target = path[1];
      taxi.progress = 0;
      taxi.route_done = false;
      if (!taxi.state || taxi.state === 'idle') {
        taxi.state = 'assigned';
      }
    }

    function applyDropoffRoute(taxi, req) {
      if (!taxi || !req) return;
      const reqRoute = Array.isArray(req.route_to_dropoff) && req.route_to_dropoff.length >= 2
        ? req.route_to_dropoff
        : (Array.isArray(taxi.route_to_dropoff) && taxi.route_to_dropoff.length >= 2
          ? taxi.route_to_dropoff
          : null);
      if (!reqRoute) return;
      const pickupId = String(req.pickup);
      if (!nodeLookup[pickupId]) return;
      taxi.current = pickupId;
      taxi.previous = null;
      const startNode = nodeLookup[pickupId];
      taxi.lon = startNode.lon;
      taxi.lat = startNode.lat;
      taxi.route = reqRoute;
      taxi.route_to_dropoff = reqRoute;
      taxi.route_phase = 'dropoff';
      taxi.route_index = 0;
      taxi.target = reqRoute[1];
      taxi.progress = 0;
      taxi.route_done = false;
    }

    function buildAssignedByTaxi() {
      const map = new Map();
      requests.forEach(req => {
        const taxiId = req.assigned_to;
        if (!taxiId || !req.request_id) return;
        if (req.status !== 'assigned' && req.status !== 'ongoing') return;
        map.set(String(taxiId), req.request_id);
      });
      return map;
    }

    function applyAssignedRequestsToFleet() {
      if (!requests.length || !fleet.length) return;
      const assignedByTaxi = buildAssignedByTaxi();
      if (!assignedByTaxi.size) return;
      fleet.forEach(taxi => {
        const reqId = taxi.request_id || assignedByTaxi.get(String(taxi.id));
        if (!reqId) return;
        if (!taxi.request_id) {
          taxi.request_id = reqId;
        }
        if (!taxi.state || taxi.state === 'idle') {
          taxi.state = 'assigned';
        }
        const req = requestIndex[reqId] || requests.find(r => r.request_id === reqId);
        if (taxi.state === 'refuel' || taxi.route_phase === 'refuel') return;
        ensurePickupRoute(taxi, req);
        normalizeTaxiState(taxi);
      });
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
      const eco = Math.random() < 0.25;
      const acceptDelay = acceptDelayMinMs + Math.random() * (acceptDelayMaxMs - acceptDelayMinMs);
      const acceptAfter = now + acceptDelay;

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
        eco: eco,
        assignment_algorithm: assignmentAlgorithm,
        route_algorithm: searchAlgorithm,
        created_at: now,
        status: 'pending',
        accepted: false,
        accepted_at: null,
        accept_after: acceptAfter,
        pickup_done: false,
        dropoff_done: false,
        completed_at: null,
        pickup_at: null
      };
      attachRequestRoute(req);
      requests.push(req);
      requestIndex[requestId] = req;
      persistRequests(true);
      persistFleet(false);
    }

    function expireRequests() {
      const now = Date.now();
      let changed = false;
      requests.forEach(req => {
        if (req.status !== 'pending') return;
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
          recordRequestMetric(req);
        }
      });
      if (changed) {
        persistRequests(true);
        persistFleet(false);
      }
    }

    function processRequestAcceptances() {
      const now = Date.now();
      let changed = false;
      requests.forEach(req => {
        if (req.status !== 'pending' || req.accepted) return;
        if (req.accept_after && now >= req.accept_after) {
          req.accepted = true;
          req.accepted_at = now;
          updateRequestStatus(req);
          if (req.status === 'ongoing') {
            storeRequestPath(req);
          }
          changed = true;
        }
      });
      if (changed) {
        persistRequests(true);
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

    loadRequestPaths();
    loadSummaryMetrics();
    scheduleNextRequest();
    refreshRequestsTable();
    setInterval(refreshRequestsTable, 1000);
    refreshMetricsTable();
    setInterval(refreshMetricsTable, 2000);
    refreshSummaryTable();
    setInterval(refreshSummaryTable, 3000);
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
        if (taxi.state === 'occupied') {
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

    function findStationByGreedy(taxi) {
      if (!Array.isArray(fuelStations) || !fuelStations.length) return null;
      const targetType = isElectricTaxi(taxi) ? 'charge' : 'fuel';
      const candidates = fuelStations.filter(station => station && station.type === targetType);
      if (!candidates.length) return null;
      const start = taxi.current;
      if (!start || !nodeLookup[start]) return null;
      const stationById = new Map();
      const targetIds = new Set();
      const stationCoords = [];
      candidates.forEach(station => {
        const id = station && station.id != null ? String(station.id) : null;
        if (!id) return;
        stationById.set(id, station);
        targetIds.add(id);
        if (station.lat != null && station.lon != null) {
          stationCoords.push([station.lat, station.lon]);
        }
      });
      if (!targetIds.size) return null;
      const startId = String(start);
      if (targetIds.has(startId)) {
        return { station: stationById.get(startId), path: [startId] };
      }
      const distanceCache = new Map();
      function heuristic(nodeId) {
        if (distanceCache.has(nodeId)) return distanceCache.get(nodeId);
        const node = nodeLookup[nodeId];
        if (!node) return Infinity;
        let best = Infinity;
        for (let i = 0; i < stationCoords.length; i++) {
          const coord = stationCoords[i];
          const dist = distanceMeters(node.lat, node.lon, coord[0], coord[1]);
          if (dist < best) best = dist;
        }
        distanceCache.set(nodeId, best);
        return best;
      }
      const open = [];
      open.push({ node: startId, h: heuristic(startId) });
      const visited = new Set();
      const parents = new Map();
      while (open.length) {
        let bestIdx = 0;
        for (let i = 1; i < open.length; i++) {
          if (open[i].h < open[bestIdx].h) {
            bestIdx = i;
          }
        }
        const currentItem = open.splice(bestIdx, 1)[0];
        const node = currentItem.node;
        if (visited.has(node)) continue;
        visited.add(node);
        if (targetIds.has(node)) {
          const path = [node];
          let cur = node;
          while (cur !== startId) {
            cur = parents.get(cur);
            if (cur == null) return { station: stationById.get(node), path: [] };
            path.push(cur);
          }
          path.reverse();
          return { station: stationById.get(node), path: path };
        }
        const neighbors = adjacency[node] || [];
        for (let i = 0; i < neighbors.length; i++) {
          const next = String(neighbors[i]);
          if (visited.has(next)) continue;
          if (!parents.has(next)) {
            parents.set(next, node);
          }
          open.push({ node: next, h: heuristic(next) });
        }
      }
      return null;
    }

    function ensureRefuelRoute(taxi) {
      if (taxi.request_id || taxi.state === 'occupied' || taxi.route_phase === 'pickup' || taxi.route_phase === 'dropoff') {
        return;
      }
      if (!belowMinAutonomy(taxi)) {
        if (taxi.state === 'refuel') taxi.state = null;
        if (taxi.route_phase === 'refuel') taxi.route_phase = null;
        taxi.refuel_target_id = null;
        taxi.refuel_started_at = null;
        taxi.waiting_for_route = false;
        return;
      }
      if (taxi.refuel_started_at != null) {
        taxi.state = 'refuel';
        taxi.route_phase = 'refuel';
        taxi.waiting_for_route = true;
        return;
      }
      taxi.state = 'refuel';
      taxi.route_phase = 'refuel';
      taxi.waiting_for_route = false;
      const found = findStationByGreedy(taxi);
      if (!found || !found.station) return;
      const targetId = String(found.station.id);
      const hasRoute = Array.isArray(taxi.route) && taxi.route.length >= 2;
      if (taxi.refuel_target_id === targetId && hasRoute && !taxi.route_done) {
        taxi.state = 'refuel';
        taxi.route_phase = 'refuel';
        return;
      }
      const path = Array.isArray(found.path) ? found.path : [];
      if (path.length < 2) {
        if (path.length === 1 && path[0] === targetId) {
          taxi.route = [];
          taxi.target = null;
          taxi.route_done = true;
          taxi.route_phase = 'refuel';
          taxi.refuel_target_id = targetId;
          taxi.state = 'refuel';
          taxi.refuel_started_at = Date.now();
          taxi.waiting_for_route = true;
        }
        return;
      }
      taxi.route = path;
      taxi.route_index = 0;
      taxi.target = path[1];
      taxi.route_phase = 'refuel';
      taxi.route_done = false;
      taxi.refuel_target_id = targetId;
      taxi.state = 'refuel';
    }

    function findStationById(stationId) {
      if (!Array.isArray(fuelStations) || !fuelStations.length) return null;
      const key = String(stationId);
      return fuelStations.find(station => station && String(station.id) === key) || null;
    }

    function handleRefuelArrival(taxi) {
      const targetId = taxi.refuel_target_id || (Array.isArray(taxi.route) ? taxi.route[taxi.route.length - 1] : null);
      if (!targetId) return;
      const station = findStationById(targetId);
      if (!station) return;
      if (!hasArrivedAtNode(taxi, targetId)) return;
      const refuelDurationMs = isElectricTaxi(taxi) ? 60000 : 10000;
      if (taxi.refuel_started_at == null) {
        taxi.refuel_started_at = Date.now();
        taxi.waiting_for_route = true;
        taxi.current_speed_kph = 0;
        taxi.route = [];
        taxi.target = null;
        taxi.route_done = true;
        taxi.route_phase = 'refuel';
        taxi.state = 'refuel';
        taxi.refuel_target_id = targetId;
        return;
      }
      if (Date.now() - taxi.refuel_started_at < refuelDurationMs) {
        taxi.waiting_for_route = true;
        taxi.current_speed_kph = 0;
        return;
      }
      const staticInfo = fleetStatic[taxi.id] || {};
      const maxAutonomy = staticInfo.autonomy_max != null ? staticInfo.autonomy_max : taxi.current_autonomy;
      if (maxAutonomy != null) {
        taxi.current_autonomy = maxAutonomy;
      }
      taxi.refuel_started_at = null;
      taxi.waiting_for_route = false;
      taxi.state = null;
      taxi.route_phase = null;
      taxi.route_done = true;
      taxi.route = [];
      taxi.target = null;
      taxi.refuel_target_id = null;
    }

    function advanceVehicle(vehicle, dt) {
      if (vehicle.waiting_for_route) {
        vehicle.current_speed_kph = 0;
        return;
      }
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
        if (!vehicle.current) {
          vehicle.current = vehicle.route[0];
          vehicle.route_index = 0;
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
      taxi.state = 'occupied';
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
      taxi.state = 'occupied';
      requestState[nodeId].active = false;
      requestState[nodeId].request_id = null;
      requestState[nodeId].type = null;
      requestState[nodeId].priority = null;
      requestState[nodeId].created_at = null;
      activeNodes.delete(nodeId);
      req.pickup_done = true;
      req.pickup_at = req.pickup_at || Date.now();
      ensureRequestAssignment(req, taxi);
      updateRequestStatus(req);
      persistRequests(true);
    }

    function ensureRequestAssignment(req, taxi) {
      if (!req || !taxi) return;
      if (!req.assigned_to && taxi.id) {
        req.assigned_to = taxi.id;
      }
      if (!req.assignment_algorithm) {
        req.assignment_algorithm = assignmentAlgorithm;
      }
      if (!req.route_algorithm) {
        req.route_algorithm = searchAlgorithm;
      }
      if (req.deadhead_km == null) {
        const pickupRoute = Array.isArray(taxi.route_to_pickup) ? taxi.route_to_pickup : null;
        if (pickupRoute && pickupRoute.length >= 2) {
          const summary = summarizePath(pickupRoute, getCostPerKmForTaxi(taxi.id));
          if (summary) {
            if (summary.distanceKm != null) req.deadhead_km = summary.distanceKm;
            if (summary.timeMin != null) req.deadhead_time_min = summary.timeMin;
          }
        }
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
        if (taxi.state === 'refuel' || taxi.route_phase === 'refuel') {
          return;
        }
        if (!taxi.request_id) {
          if (belowMinAutonomy(taxi)) {
            return;
          }
          for (let i = 0; i < activePickup.length; i++) {
            const nodeId = activePickup[i];
            const node = nodeLookup[nodeId];
            if (!node) continue;
            if (hasArrivedAtNode(taxi, nodeId)) {
              const reqId = requestState[nodeId].request_id;
              if (!reqId || !requestIndex[reqId]) break;
              taxi.request_id = reqId;
              taxi.state = 'occupied';
              requestState[nodeId].active = false;
              requestState[nodeId].request_id = null;
              requestState[nodeId].type = null;
              requestState[nodeId].priority = null;
              requestState[nodeId].created_at = null;
              activeNodes.delete(nodeId);
              requestIndex[reqId].pickup_done = true;
              requestIndex[reqId].pickup_at = requestIndex[reqId].pickup_at || Date.now();
              ensureRequestAssignment(requestIndex[reqId], taxi);
              updateRequestStatus(requestIndex[reqId]);
              persistRequests(true);
              break;
            }
          }
        } else {
          const req = requestIndex[taxi.request_id];
          if (!req) {
            taxi.request_id = null;
            taxi.state = 'idle';
            return;
          }
          if (!req.pickup_done) {
            const pickupId = req.pickup;
            const state = requestState[pickupId];
            const node = nodeLookup[pickupId];
            if (!node) return;
            if (hasArrivedAtNode(taxi, pickupId)) {
              if (state && state.active && state.request_id === req.request_id) {
                state.active = false;
                state.request_id = null;
                state.type = null;
                state.priority = null;
                state.created_at = null;
              }
              activeNodes.delete(pickupId);
              req.pickup_done = true;
              req.pickup_at = req.pickup_at || Date.now();
              taxi.state = 'occupied';
              ensureRequestAssignment(req, taxi);
              applyDropoffRoute(taxi, req);
              updateRequestStatus(req);
              persistRequests(true);
              persistFleet(false);
            }
            return;
          }
          if (taxi.state !== 'occupied') {
            taxi.state = 'occupied';
          }
          if (taxi.route_phase !== 'dropoff' || !Array.isArray(taxi.route) || taxi.route.length < 2) {
            applyDropoffRoute(taxi, req);
          }
          const nodeId = req.dropoff;
          const state = requestState[nodeId];
          if (!state || !state.active || state.type !== 'drop off') return;
          const node = nodeLookup[nodeId];
          if (!node) return;
          if (hasArrivedAtNode(taxi, nodeId)) {
            requestState[nodeId].active = false;
            requestState[nodeId].request_id = null;
            requestState[nodeId].type = null;
            requestState[nodeId].priority = null;
            requestState[nodeId].created_at = null;
            activeNodes.delete(nodeId);
            taxi.request_id = null;
            taxi.state = 'idle';
            taxi.route_phase = null;
            taxi.route_done = true;
            taxi.route = [];
            taxi.target = null;
            taxi.waiting_for_route = false;
            req.dropoff_done = true;
            updateRequestStatus(req);
            recordRequestMetric(req);
            persistRequests(true);
            ensureRefuelRoute(taxi);
          }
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
      fleet.forEach(taxi => normalizeTaxiState(taxi));
      processRequestAcceptances();
      fleet.forEach(v => ensureRefuelRoute(v));
      fleet.forEach(v => advanceVehicle(v, dt));
      fleet.forEach(v => handleRefuelArrival(v));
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
  

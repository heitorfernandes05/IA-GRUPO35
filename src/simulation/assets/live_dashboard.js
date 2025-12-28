    // Decode payload from base64-encoded JSON
    const payload = JSON.parse(atob(__PAYLOAD_B64__));

    const nodes = payload.nodes;
    const edges = payload.edges;
    const adjacency = payload.adjacency;
    const viewCenter = payload.center;
    const images = payload.images || {};
    const requestCandidates = payload.request_candidates || [];
    const requestCfg = payload.requests_cfg || {};
    const requestsPort = payload.requests_port || 8766;
    const fleetPort = payload.fleet_port || 8776;
    const requestsEndpoint = `http://127.0.0.1:${requestsPort}/requests`;
    const fleetEndpoint = `http://127.0.0.1:${fleetPort}/fleet`;
    let fleet = payload.vehicles;
    let running = Boolean(payload.running);
    let speedMult = Number(payload.speed) || 1.0;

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
    edges.forEach(function(e) {
      if (!e || !e.source || !e.target) return;
      const key = `${e.source}->${e.target}`;
      const speed = Number(e.speed_kph);
      edgeSpeed[key] = Number.isFinite(speed) ? speed : defaultSpeedKph;
      const len = Number(e.length_km);
      edgeLength[key] = Number.isFinite(len) ? len * 1000 : null;
    });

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
        if (info.layer && info.layer.id === 'requests-active') {
          const pickup = (info.object.pickup_lat != null && info.object.pickup_lon != null)
            ? `${info.object.pickup_lat.toFixed(5)}, ${info.object.pickup_lon.toFixed(5)}`
            : '—';
          const dropoff = (info.object.dropoff_lat != null && info.object.dropoff_lon != null)
            ? `${info.object.dropoff_lat.toFixed(5)}, ${info.object.dropoff_lon.toFixed(5)}`
            : '—';
          const req = info.object.request_id ? requestIndex[info.object.request_id] : null;
          const status = req ? req.status : 'pending';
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
              `<b>Estado:</b> ${status}<br>` +
              `<b>Tempo:</b> ${elapsed}<br>` +
              `<b>Pickup:</b> ${pickup}<br>` +
              `<b>Dropoff:</b> ${dropoff}`
          };
        }
        if (info.layer && info.layer.id && info.layer.id.startsWith('fleet')) {
          const req = info.object.request_id ? info.object.request_id : '—';
          return {
            html: `<b>Táxi:</b> ${info.object.id}<br>` +
              `<b>Tipo:</b> ${info.object.type}<br>` +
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

    const requestState = {};
    requestCandidates.forEach(function(item) {
      requestState[item.id] = {
        active: false,
        request_id: null,
        type: null,
        region: item.region,
        zone: item.zone,
        created_at: null
      };
    });

    fleet.forEach(v => {
      if (!v.request_id) v.request_id = null;
      if (typeof v.occupied !== 'boolean') v.occupied = false;
    });

    let requests = [];
    let requestIndex = {};
    let activeNodes = new Set();
    let requestCounter = 0;
    let lastPersist = 0;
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

    let lastFleetPersist = 0;
    function persistFleet(force) {
      const now = Date.now();
      if (!force && now - lastFleetPersist < 1000) return;
      lastFleetPersist = now;
      const fleetPayload = fleet.map(v => ({
        id: v.id,
        type: v.type,
        occupied: Boolean(v.occupied),
        request_id: v.request_id,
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
      } else {
        req.status = 'pending';
      }
    }

    function createRequest() {
      if (activeRequestCount() >= maxActive) return;
      const available = requestCandidates.filter(item => !activeNodes.has(item.id));
      if (available.length < 2) return;
      const pickIndex = Math.floor(Math.random() * available.length);
      const pickup = available[pickIndex];
      available.splice(pickIndex, 1);
      const dropoff = available[Math.floor(Math.random() * available.length)];
      requestCounter += 1;
      const requestId = `REQ-${String(requestCounter).padStart(4, '0')}`;
      const now = Date.now();

      requestState[pickup.id].active = true;
      requestState[pickup.id].request_id = requestId;
      requestState[pickup.id].type = 'pick-up';
      requestState[pickup.id].created_at = now;

      requestState[dropoff.id].active = true;
      requestState[dropoff.id].request_id = requestId;
      requestState[dropoff.id].type = 'drop off';
      requestState[dropoff.id].created_at = now;

      activeNodes.add(pickup.id);
      activeNodes.add(dropoff.id);
      const req = {
        request_id: requestId,
        pickup: pickup.id,
        dropoff: dropoff.id,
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
        if (req.status !== 'pending') return;
        const expired = now - req.created_at >= expirySeconds * 1000;
        if (expired) {
          changed = true;
          [req.pickup, req.dropoff].forEach(nodeId => {
            if (requestState[nodeId] && requestState[nodeId].request_id === req.request_id) {
              requestState[nodeId].active = false;
              requestState[nodeId].request_id = null;
              requestState[nodeId].type = null;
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

    const requestIcons = {
      pickup_active: { url: images.pickup_active, width: 441, height: 427, anchorY: 213 },
      pickup_inactive: { url: images.pickup_inactive, width: 440, height: 426, anchorY: 213 },
      dropoff_active: { url: images.dropoff_active, width: 442, height: 429, anchorY: 214 }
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
            iconKey = 'pickup_active';
            isActive = true;
          } else if (state.type === 'drop off') {
            iconKey = 'dropoff_active';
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
      layers: [edgesLayer, nodesLayer].concat(buildRequestLayers(), taxiLayers)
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

      if (!vehicle.target || !nodeLookup[vehicle.target]) {
        vehicle.target = chooseNext(vehicle.current, vehicle.previous);
        vehicle.progress = 0;
      }

      const start = nodeLookup[vehicle.current];
      const end = vehicle.target ? nodeLookup[vehicle.target] : null;
      if (!start || !end) return;

      const key = `${vehicle.current}->${vehicle.target}`;
      const speedKph = edgeSpeed[key] || defaultSpeedKph;
      const lengthM = edgeLength[key] || distanceMeters(start.lat, start.lon, end.lat, end.lon);
      const speedMps = (speedKph * speedMult * (vehicle.speed_factor || 1)) / 3.6;
      const delta = lengthM > 0 ? (speedMps * dt) / lengthM : 0;
      vehicle.progress += delta;

      while (vehicle.target && vehicle.progress >= 1) {
        vehicle.previous = vehicle.current;
        vehicle.current = vehicle.target;
        vehicle.progress -= 1;
        vehicle.target = chooseNext(vehicle.current, vehicle.previous);
        if (!vehicle.target || !nodeLookup[vehicle.target]) break;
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
        if (!taxi.request_id) {
          for (let i = 0; i < activePickup.length; i++) {
            const nodeId = activePickup[i];
            const node = nodeLookup[nodeId];
            if (!node) continue;
            if (distanceMeters(taxi.lat, taxi.lon, node.lat, node.lon) <= pickupRadiusMeters) {
              const reqId = requestState[nodeId].request_id;
              if (!reqId || !requestIndex[reqId]) break;
              taxi.request_id = reqId;
              taxi.occupied = true;
              requestState[nodeId].active = false;
              requestState[nodeId].request_id = null;
              requestState[nodeId].type = null;
              requestState[nodeId].created_at = null;
              activeNodes.delete(nodeId);
              requestIndex[reqId].pickup_done = true;
              requestIndex[reqId].pickup_at = requestIndex[reqId].pickup_at || Date.now();
              updateRequestStatus(requestIndex[reqId]);
              persistRequests(true);
              break;
            }
          }
        } else {
          const req = requestIndex[taxi.request_id];
          if (!req) {
            taxi.request_id = null;
            taxi.occupied = false;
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
            requestState[nodeId].created_at = null;
            activeNodes.delete(nodeId);
            taxi.request_id = null;
            taxi.occupied = false;
            req.dropoff_done = true;
            updateRequestStatus(req);
            persistRequests(true);
          }
        }
      });
    }

    function updateTaxiLayers() {
      const fresh = fleet.map(v => Object.assign({}, v));
      taxiLayers = createTaxiLayers(fresh, images);
      deckgl.setProps({
        layers: [edgesLayer, nodesLayer].concat(buildRequestLayers(), taxiLayers)
      });
    }

    function step(dt) {
      if (!running) return;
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
  

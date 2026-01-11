    // Shared helpers for search algorithms and route metrics.
    function haversineKm(lat1, lon1, lat2, lon2) {
      const r = 6371.0;
      const dLat = (lat2 - lat1) * Math.PI / 180;
      const dLon = (lon2 - lon1) * Math.PI / 180;
      const a = Math.sin(dLat / 2) ** 2
        + Math.cos(lat1 * Math.PI / 180) * Math.cos(lat2 * Math.PI / 180) * Math.sin(dLon / 2) ** 2;
      return 2 * r * Math.asin(Math.sqrt(a));
    }

    function reconstructPath(parents, start, goal) {
      if (!(goal in parents)) return [];
      const path = [goal];
      let current = goal;
      while (current !== start) {
        current = parents[current];
        if (current == null) return [];
        path.push(current);
      }
      path.reverse();
      return path;
    }

    class MinHeap {
      constructor() {
        this.data = [];
      }
      push(item) {
        this.data.push(item);
        this._bubbleUp(this.data.length - 1);
      }
      pop() {
        if (this.data.length === 0) return null;
        const top = this.data[0];
        const end = this.data.pop();
        if (this.data.length > 0) {
          this.data[0] = end;
          this._sinkDown(0);
        }
        return top;
      }
      _bubbleUp(index) {
        const item = this.data[index];
        while (index > 0) {
          const parentIdx = Math.floor((index - 1) / 2);
          const parent = this.data[parentIdx];
          if (item.f >= parent.f) break;
          this.data[parentIdx] = item;
          this.data[index] = parent;
          index = parentIdx;
        }
      }
      _sinkDown(index) {
        const length = this.data.length;
        const item = this.data[index];
        while (true) {
          let leftIdx = 2 * index + 1;
          let rightIdx = 2 * index + 2;
          let swapIdx = null;
          if (leftIdx < length) {
            if (this.data[leftIdx].f < item.f) {
              swapIdx = leftIdx;
            }
          }
          if (rightIdx < length) {
            const right = this.data[rightIdx];
            if ((swapIdx === null && right.f < item.f)
              || (swapIdx !== null && right.f < this.data[swapIdx].f)) {
              swapIdx = rightIdx;
            }
          }
          if (swapIdx === null) break;
          this.data[index] = this.data[swapIdx];
          this.data[swapIdx] = item;
          index = swapIdx;
        }
      }
    }

    let localSpeedCache = new Map();
    let localSpeedCacheVersion = -1;

    function localTrafficSpeed(nodeId, fallbackSpeed) {
      const version = (typeof trafficVersion === 'number') ? trafficVersion : -1;
      if (localSpeedCacheVersion !== version) {
        localSpeedCache = new Map();
        localSpeedCacheVersion = version;
      }
      const key = String(nodeId);
      if (localSpeedCache.has(key)) return localSpeedCache.get(key);
      const neighbors = adjacency[key] || [];
      if (!neighbors.length) {
        localSpeedCache.set(key, fallbackSpeed);
        return fallbackSpeed;
      }
      let total = 0;
      let count = 0;
      for (let i = 0; i < neighbors.length; i++) {
        const next = neighbors[i];
        const edgeKey = `${key}->${next}`;
        const speed = edgeSpeed[edgeKey] || fallbackSpeed;
        total += speed;
        count += 1;
      }
      const avg = count ? total / count : fallbackSpeed;
      localSpeedCache.set(key, avg);
      return avg;
    }

    function heuristicCost(current, goal, costPerKm) {
      const src = nodeLookup[current];
      const dst = nodeLookup[goal];
      if (!src || !dst) return 0;
      const distKm = haversineKm(src.lat, src.lon, dst.lat, dst.lon);
      const fallbackSpeed = (typeof defaultSpeedKph === 'number' && defaultSpeedKph > 0)
        ? defaultSpeedKph
        : 50.0;
      const localSpeed = localTrafficSpeed(current, fallbackSpeed);
      const speedKph = Math.max(5, localSpeed);
      const timeMin = (distKm / speedKph) * 60;
      const money = distKm * costPerKm;
      return timeMin + money;
    }

    function edgeMetrics(source, target, costPerKm) {
      const key = `${source}->${target}`;
      const lenMeters = edgeLength[key];
      const lengthKm = Number.isFinite(lenMeters) ? lenMeters / 1000 : null;
      const speed = edgeSpeed[key] || defaultSpeedKph;
      const timeMin = lengthKm != null ? (lengthKm / speed) * 60 : 0;
      const money = lengthKm != null ? lengthKm * costPerKm : 0;
      return {
        lengthKm: lengthKm,
        timeMin: timeMin,
        money: money,
        total: timeMin + money
      };
    }

    function summarizePath(path, costPerKm) {
      if (!path || path.length < 2) return null;
      let totalKm = 0;
      let totalTime = 0;
      let totalCost = 0;
      for (let i = 0; i < path.length - 1; i++) {
        const metrics = edgeMetrics(path[i], path[i + 1], costPerKm);
        if (metrics.lengthKm != null) totalKm += metrics.lengthKm;
        totalTime += metrics.timeMin;
        totalCost += metrics.total;
      }
      return {
        distanceKm: totalKm,
        timeMin: totalTime,
        cost: totalCost
      };
    }

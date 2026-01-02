    function astarPath(start, goal, costPerKm) {
      if (start === goal) return [start];
      const open = new MinHeap();
      const parents = {};
      const gScore = {};
      const closed = new Set();
      parents[start] = null;
      gScore[start] = 0;
      open.push({ f: heuristicCost(start, goal, costPerKm), node: start });
      while (true) {
        const currentItem = open.pop();
        if (!currentItem) break;
        const current = currentItem.node;
        if (closed.has(current)) continue;
        if (current === goal) {
          return reconstructPath(parents, start, goal);
        }
        closed.add(current);
        const neighbors = adjacency[current] || [];
        for (let i = 0; i < neighbors.length; i++) {
          const next = neighbors[i];
          if (closed.has(next)) continue;
          const edge = edgeMetrics(current, next, costPerKm);
          const tentativeG = gScore[current] + edge.total;
          if (tentativeG < (gScore[next] ?? Infinity)) {
            parents[next] = current;
            gScore[next] = tentativeG;
            const fScore = tentativeG + heuristicCost(next, goal, costPerKm);
            open.push({ f: fScore, node: next });
          }
        }
      }
      return [];
    }

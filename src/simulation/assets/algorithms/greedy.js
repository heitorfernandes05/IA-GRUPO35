    function greedyPath(start, goal, costPerKm) {
      if (start === goal) return [start];
      const open = new MinHeap();
      const parents = {};
      const visited = new Set();
      parents[start] = null;
      open.push({ f: heuristicCost(start, goal, costPerKm), node: start });
      while (true) {
        const currentItem = open.pop();
        if (!currentItem) break;
        const current = currentItem.node;
        if (visited.has(current)) continue;
        if (current === goal) {
          return reconstructPath(parents, start, goal);
        }
        visited.add(current);
        const neighbors = adjacency[current] || [];
        for (let i = 0; i < neighbors.length; i++) {
          const next = neighbors[i];
          if (visited.has(next)) continue;
          if (!(next in parents)) parents[next] = current;
          open.push({ f: heuristicCost(next, goal, costPerKm), node: next });
        }
      }
      return [];
    }

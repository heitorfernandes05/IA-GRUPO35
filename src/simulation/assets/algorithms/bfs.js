    function bfsPath(start, goal) {
      if (start === goal) return [start];
      const queue = [start];
      const parents = {};
      const visited = new Set([start]);
      parents[start] = null;
      while (queue.length) {
        const node = queue.shift();
        const neighbors = adjacency[node] || [];
        for (let i = 0; i < neighbors.length; i++) {
          const next = neighbors[i];
          if (visited.has(next)) continue;
          visited.add(next);
          parents[next] = node;
          if (next === goal) {
            return reconstructPath(parents, start, goal);
          }
          queue.push(next);
        }
      }
      return [];
    }

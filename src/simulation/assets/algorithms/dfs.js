    function dfsPath(start, goal) {
      if (start === goal) return [start];
      const stack = [start];
      const parents = {};
      const visited = new Set();
      parents[start] = null;
      while (stack.length) {
        const node = stack.pop();
        if (visited.has(node)) continue;
        visited.add(node);
        if (node === goal) {
          return reconstructPath(parents, start, goal);
        }
        const neighbors = adjacency[node] || [];
        for (let i = neighbors.length - 1; i >= 0; i--) {
          const next = neighbors[i];
          if (!visited.has(next)) {
            if (!(next in parents)) parents[next] = node;
            stack.push(next);
          }
        }
      }
      return [];
    }

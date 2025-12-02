
# Problem Formulation – Gestão Otimizada de Frota de Táxis

## 1. Estado inicial

- **Frota heterogénea**: lista de veículos `V = {v1, v2, ..., vn}` com atributos (tipo de energia, autonomia máxima, carga atual, capacidade de passageiros, custo/km).
- **Localização corrente**: cada veículo está parado num nó do grafo urbano `G = (N, E)` que representa a cidade (estação de táxis, posto de carregamento ou rua).
- **Pedidos ativos**: conjunto `R` de pedidos pendentes com campos (origem, destino, timestamp, número de passageiros, prioridade).
- **Infraestrutura energética**: disponibilidade inicial de postos de carregamento (nós com potência, preço/kWh e estado livre/ocupado).
- **Condições ambientais**: matriz de tempo de deslocação por aresta resultante de trânsito conhecido à partida.

## 2. Teste objetivo

Um estado é objetivo quando:

1. Todos os pedidos pendentes até ao instante `t` foram atribuídos e concluídos, ou etiquetados como “não servidos” com justificação aceitável (e.g., falta de autonomia).
2. A soma ponderada de custos operacionais, energéticos e de penalizações é mínima entre todas as soluções disponíveis.

Na prática, o algoritmo termina quando não existem pedidos na fila `R` e não há veículos ativos a executar ações, reportando o plano aplicável com menor custo acumulado.

## 3. Operadores (ações possíveis)

| Operador | Pré-condições | Efeitos | Observações |
|----------|---------------|---------|-------------|
| **AssignRequest(v, r)** | veículo `v` livre, autonomia suficiente para rota origem→destino, capacidade compatível | pedido `r` passa a “em serviço”; veículo assume trajeto | prioridade dada a veículos mais próximos ou com padrão energético adequado |
| **Move(v, nᵢ→nⱼ)** | arco `(nᵢ, nⱼ)` disponível, veículo a caminho de um pedido ou reposicionamento | atualiza localização, reduz energia segundo custo/km | pode ser ação “deadheading” para equilibrar frota |
| **Pickup(v, r)** | veículo chegou à origem do pedido `r` | estado do pedido muda para “com passageiro” | sincroniza início da contagem de tempo de serviço |
| **Dropoff(v, r)** | veículo no destino do pedido | pedido é concluído, receita adicionada, veículo volta a livre | desencadeia decisão de próximo pedido ou recarga |
| **Recharge(v, station)** | veículo presente num nó com carregador disponível | energia sobe de acordo com potência e duração, custo energético adicionado | pode bloquear estação durante `Δt`, afetando outros veículos |
| **Wait(v, Δt)** | nenhuma outra ação prioritária disponível | mantém localização, incrementa relógio global | útil para sincronizar com pedidos futuros ou postos ocupados |

Os operadores encapsulam tanto ações discretas (pickup/dropoff) como decisões estratégicas (reposicionar, esperar). Todas alteram o estado global e modificam o custo parcial.

## 4. Função de custo

A função de custo total `C` combina componentes ponderadas:

```
C = α · C_distância + β · C_energia + γ · C_tempo + δ · Penalizações
```

- `C_distância`: quilómetros percorridos (em serviço e em vazio) multiplicados pelo custo/km de cada veículo.
- `C_energia`: energia consumida ou comprada em postos (preço variável por estação e horário).
- `C_tempo`: tempo de resposta (pedido → pickup) e tempo total de viagem, usado para refletir qualidade do serviço.
- `Penalizações`: valores adicionados para pedidos não atendidos, espera excessiva, emissões de CO₂ acima de metas ou violações operacionais (falta de autonomia, congestionamento evitável).

Os pesos `(α, β, γ, δ)` permitem ajustar o foco (eficiência económica, sustentabilidade, nível de serviço). A função é acumulativa, aditiva por transição, e garante comparabilidade entre árvores de procura, facilitando algoritmos como Uniform Cost, A* ou Greedy com heurísticas compatíveis.

---

> Este documento modela a fase 1 do projeto, servindo como base para a implementação dos algoritmos de procura e para o desenho das heurísticas em `src/`.

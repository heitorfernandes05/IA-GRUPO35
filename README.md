# 🚕 TaxiGreen BRAGA – Simulação Inteligente de Frota

Projeto de Inteligência Artificial para simulação e gestão de uma frota de táxis na cidade de Braga.  
A versão atual usa um grafo rodoviário filtrado da cidade, animação em tempo real no browser com Deck.gl, geração contínua de pedidos, estados dinâmicos de frota, tráfego variável e pontos de abastecimento/recarga.

## Objetivo

Simular uma frota de táxis a circular no grafo rodoviário de Braga, com:

- táxis elétricos e a combustão;
- pedidos normais e premium;
- pontos de `pick-up` e `drop-off`;
- consumo energético dinâmico;
- tráfego variável por aresta;
- pontos de abastecimento e carregamento;
- algoritmos de procura/atribuição como BFS, DFS, Greedy e A*.

## Instalação

Recomenda-se executar tudo a partir da raiz do projeto.

```bash
pip install -r requirements.txt
```

## Execução rápida

Se os ficheiros em `data/` já existirem, basta correr:

```bash
streamlit run src/simulation/live_dashboard.py
```

A dashboard abre no browser e mostra:

- grafo de Braga;
- táxis em movimento;
- pedidos ativos e inativos;
- tabela de pedidos ativos;
- tabela de táxis ativos;
- pontos de combustível/recarga;
- parâmetros ajustáveis na barra lateral.

## Preparação dos dados

### 1. Gerar ou atualizar o grafo base

O ficheiro base usado pelo projeto é:

```text
data/map_data.json
```

Pode ser gerado com:

```bash
python src/osm_braga_loader.py --radius 10 --max-nodes 12000 --highways motorway,trunk,primary,secondary,tertiary,residential
```

Notas:

- `--radius` define o raio em quilómetros a partir do centro usado no loader.
- `--highways` define os tipos de vias OSM a incluir.
- `--max-nodes` limita o tamanho do grafo final.

### 2. Filtrar o grafo para a simulação

A simulação usa uma versão filtrada e mais leve:

```bash
python src/simulation/filter_map.py --radius 5
```

Isto gera:

```text
data/filtered_graph.json
```

O filtro:

- seleciona nós dentro do raio definido a partir da Avenida da Liberdade;
- mantém apenas a componente principal conectada;
- adiciona informação de freguesia quando disponível;
- preserva arestas, geometrias, tipos de via, direção e velocidades.

### 3. Gerar a frota inicial

```bash
python src/simulation/fleet/generate_fleet.py
```

Isto gera:

```text
data/fleet_demo.json
```

Este ficheiro contém os dados estáticos iniciais dos veículos:

- `vehicle_id`;
- tipo do veículo;
- capacidade;
- autonomia máxima;
- autonomia inicial;
- consumo base;
- custo operacional por quilómetro.

Durante a simulação, o estado atual da frota é escrito em:

```text
data/fleet_state.json
```

### 4. Gerar pontos de abastecimento e recarga

```bash
python src/simulation/fuel_stations_generator.py
```

Isto gera:

```text
data/fuel_stations.json
```

O gerador evita:

- rotundas;
- pontos demasiado próximos;
- colisões com pontos candidatos de pedidos.

## Ficheiros principais

### Dashboard

```text
src/simulation/live_dashboard.py
```

Responsável por:

- carregar dados iniciais;
- preparar payload para o browser;
- arrancar servidores locais de estado;
- iniciar atualização dinâmica de tráfego;
- embutir a visualização Deck.gl no Streamlit.

### Visualização e simulação no browser

```text
src/simulation/assets/live_dashboard.js
```

Contém a lógica dinâmica da simulação:

- animação dos táxis;
- atualização apenas das camadas dinâmicas;
- geração contínua de pedidos;
- atualização de `requests_state.json`;
- atualização de `fleet_state.json`;
- consumo energético;
- lógica de pickup/dropoff;
- tabelas interativas;
- tooltips;
- leitura de velocidades dinâmicas de tráfego.

### Frota

```text
src/simulation/fleet/generate_fleet.py
src/simulation/fleet/animate_fleet.py
```

`generate_fleet.py` cria a frota inicial.  
`animate_fleet.py` contém utilitários de movimento, escolha de nós vizinhos e carregamento da frota.

### Pedidos

```text
src/simulation/request_generator.py
```

Responsável por:

- gerar candidatos a pontos de recolha;
- evitar rotundas;
- evitar pontos adjacentes;
- favorecer zonas focais da cidade;
- criar servidor local para guardar estados;
- escrever `request_candidates.json`.

Ficheiros gerados:

```text
data/request_candidates.json
data/requests_state.json
```

### Tráfego

```text
src/simulation/traffic_simulation.py
```

Gera fatores de trânsito dinâmicos por aresta e escreve:

```text
data/traffic_state.json
```

O fator de trânsito:

- varia entre `0` e `1`;
- é maior em arestas curtas;
- é maior perto do centro de Braga;
- varia ciclicamente entre períodos calmos e congestionados;
- reduz a velocidade dinâmica da aresta.

### Algoritmos

```text
src/simulation/assets/algorithms/
```

Inclui:

- `bfs.js`;
- `dfs.js`;
- `greedy.js`;
- `astar.js`;
- `search_utils.js`.

São usados para procurar caminhos e apoiar a atribuição de pedidos.

## Ficheiros dinâmicos em `data/`

| Ficheiro | Função |
|---|---|
| `map_data.json` | Grafo base completo |
| `filtered_graph.json` | Grafo filtrado usado pela simulação |
| `fleet_demo.json` | Dados estáticos iniciais da frota |
| `fleet_state.json` | Estado atual dos táxis |
| `request_candidates.json` | Pontos possíveis de recolha/largada |
| `requests_state.json` | Estado atual dos pedidos |
| `fuel_stations.json` | Pontos de abastecimento/recarga |
| `traffic_state.json` | Tráfego dinâmico por aresta |

## Modelo de custos

O projeto já mantém informação necessária para calcular custos como:

```text
C = A * custo_operacional + B * custo_tempo + C * penalizações
```

Na implementação atual:

- o custo operacional base vem de `consumption_cost` nos veículos;
- o tempo de viagem depende da distância e da velocidade dinâmica da aresta;
- a velocidade dinâmica é afetada pelo tráfego em `traffic_state.json`;
- prioridades de pedidos existem como `normal` ou `premium`.

As penalizações completas de serviço ainda podem ser expandidas conforme a estratégia final de otimização.

## Comandos úteis

Regenerar grafo filtrado:

```bash
python src/simulation/filter_map.py --radius 5
```

Regenerar frota:

```bash
python src/simulation/fleet/generate_fleet.py
```

Regenerar pontos de abastecimento:

```bash
python src/simulation/fuel_stations_generator.py
```

Executar dashboard:

```bash
streamlit run src/simulation/live_dashboard.py
```

## Resolução de problemas

### `ModuleNotFoundError: No module named 'src'`

Executa os comandos a partir da raiz do projeto:

```bash
cd /home/heitor/Documents/IA/IA-GRUPO35
streamlit run src/simulation/live_dashboard.py
```

### Estados antigos ou incoerentes

Se a simulação mostrar dados antigos, remove os estados dinâmicos e volta a correr a dashboard:

```bash
rm data/fleet_state.json data/requests_state.json data/traffic_state.json
streamlit run src/simulation/live_dashboard.py
```

### O grafo não aparece

Confirma que existe:

```text
data/filtered_graph.json
```

Se não existir, gera novamente:

```bash
python src/simulation/filter_map.py --radius 5
```

### Os pedidos não aparecem

Confirma que a dashboard conseguiu gerar:

```text
data/request_candidates.json
data/requests_state.json
```

Se necessário, reinicia o Streamlit.

## Estado atual

A simulação principal está centralizada em:

```bash
streamlit run src/simulation/live_dashboard.py
```

Essa é a versão recomendada para demonstração do projeto.

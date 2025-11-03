# 🚖 Projeto de Inteligência Artificial – Gestão Otimizada de Frota de Táxis - Grupo 35

## 🧩 Tema
**Resolução de Problemas – Algoritmos de Procura**

Este projeto tem como objetivo o desenvolvimento de algoritmos de procura aplicados à gestão inteligente de uma frota de táxis heterogénea (veículos elétricos e a combustão), otimizando a eficiência operacional, o custo energético e o impacto ambiental.

---

## 🎯 Objetivos Principais

- Formular o problema como um **problema de procura** (estado inicial, operadores, custo e teste objetivo).  
- Representar a **cidade como um grafo**, onde os nós representam localizações e as arestas correspondem a caminhos com distâncias ou tempos.  
- Desenvolver e comparar **estratégias de procura informada e não informada**.  
- Criar uma **simulação dinâmica** com chegada aleatória de pedidos e variação de autonomia dos veículos.  
- Avaliar o desempenho dos algoritmos com métricas quantitativas como tempo médio de resposta, custos e emissões.  
- Simular **condições dinâmicas** (alterações de trânsito, falhas em estações de recarga, etc.).

---

## 👥 Grupo

| Número de Aluno  | Nome |  
|--------|------------------|
| a106933 | Heitor Araújo Fernandes  |
| a107378 | Henrique Moura Palma Brito |
| a106874 | José Pedro Joaquim Pereira |
| a106798 | Sofia Margarida Rodrigues Freitas |

---

## 🗂️ Estrutura do Projeto

```bash
IA-GRUPOX/
├── README.md
├── requirements.txt
├── data/
│   ├── map_data.json
│   ├── vehicles.csv
│   └── requests.csv
├── src/
│   ├── problem_formulation.py
│   ├── graph_builder.py
│   ├── entities.py
│   ├── cost_functions.py
│   ├── uninformed_search.py
│   ├── informed_search.py
│   ├── heuristics.py
│   ├── evaluation.py
│   ├── main.py
│   └── simulation/
│       ├── request_generator.py
│       ├── energy_manager.py
│       ├── traffic_simulation.py
│       └── visualization.py
├── docs/
│   ├── problem_formulation.md
│   ├── references_summary.md
│   └── design_diagram.png
└── results/
    ├── metrics.csv
    ├── comparison_plots.png
    └── summary_report.md
```
---

## ⚙️ Instalação e Configuração

### 1. Instalar dependências

```bash
pip install -r requirements.txt
```
---

## 🚀 Execução do Projeto
### 1. Executar o ficheiro principal
```bash
python src/main.py
```
<br>

### 2. Os resultados e métricas geradas serão guardados na pasta
```bash
results/
```
<br>

### 3. As visualizações de rotas, consumo e desempenho podem ser consultadas em
```bash
src/simulation/visualization.py
```

---

## 📊 Métricas de Avaliação

- Tempo médio de resposta por pedido
- Taxa de ocupação da frota
- Custos operacionais totais
- Emissões de CO₂ estimadas
- Número de pedidos não atendidos
- Quilómetros percorridos sem passageiros

---

## 🧠 Estratégias de Procura Implementadas
- **Não informadas**
    - Breadth-First Search (BFS)
    - Depth-First Search (DFS)
    - Uniform Cost Search

- **Informadas**
    - Greedy Search
    - A* Search

- **Heurísticas**
    - Distância euclidiana ou Manhattan
    - Penalização por baixa autonomia
    - Preferência ambiental
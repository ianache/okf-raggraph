# Memory Engine - Motor de Memoria Dinámica Episódico-Semántica

Un motor de memoria inteligente que combina búsqueda híbrida (saliencia + PageRank), procesamiento asincrónico y persistencia en Neo4j. Diseñado para ser ejecutado localmente con Ollama e integrado en agentes de IA mediante protocolo MCP (Model Context Protocol).

## 🎯 Características Principales

- **Episodios Persistentes**: Almacenamientos automáticos en Neo4j con timestamps y saliencia dinámica
- **Búsqueda Híbrida**: Combina saliencia temporal + PageRank para recuperación inteligente
- **Procesamiento Asincrónico**: Inserción no-bloqueante (< 1ms en hilo principal) con cola de trabajo
- **Doble Interfaz**: CLI administrativa (Typer/Rich) + Servidor MCP para agentes de IA
- **Consolidación Automática**: Agrupa episodios relacionados para mejora de rendimiento
- **Dead Letter Queue (DLQ)**: Recuperación automática de episodios fallidos

## 🏗️ Arquitectura del Sistema

```mermaid
graph TB
    subgraph Interfaces["🖥️ INTERFACES / CONSUMIDORES"]
        CLI["CLI Administrativa<br/>(Typer + Rich)<br/>add, search, health, ingest-okf"]
        MCP["Servidor MCP<br/>(FastMCP)<br/>Protocolo stdio para agentes IA"]
    end

    subgraph Core["⚙️ MOTOR CORE"]
        Agent["🧠 Neo4jMemoryAgent<br/>- Búsqueda híbrida<br/>- Gestión episodios<br/>- Consolidación"]
        Worker["⏲️ AsyncMemoryWorker<br/>- Procesamiento en batch<br/>- Retry logic<br/>- DLQ handling"]
        Config["⚙️ Settings<br/>(Pydantic)<br/>Neo4j, Ollama,<br/>Parámetros"]
    end

    subgraph Storage["💾 PERSISTENCIA"]
        Neo4j["Neo4j Graph Database<br/>- Nodos: Episode, Concept<br/>- Relaciones: RELATED_TO<br/>- Índices: FTS, constraints"]
    end

    subgraph LLM["🤖 GENERACIÓN DE EMBEDDINGS"]
        Ollama["Ollama Local<br/>(llama3.1 por defecto)<br/>Embeddings + Reasoning"]
    end

    CLI --> Agent
    MCP --> Agent
    Agent --> Worker
    Config -.-> Agent
    Config -.-> Worker
    Worker --> Neo4j
    Agent --> Neo4j
    Agent -.-> Ollama

    style Interfaces fill:#e1f5ff
    style Core fill:#f3e5f5
    style Storage fill:#e8f5e9
    style LLM fill:#fff3e0
```

## 📋 Requisitos Previos

### Obligatorios
- **Python >= 3.11**
- **Neo4j 5.x** (Community o Enterprise)
- **Ollama** con modelo `llama3.1`
- **Docker & Docker Compose** (para Neo4j)

### Verificar Versiones
```bash
python --version  # >= 3.11
docker --version
docker compose version
```

## 🚀 Instalación y Configuración

### Paso 1: Clonar y Activar Entorno Virtual

```bash
# Windows (PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Linux/macOS
python -m venv .venv
source .venv/bin/activate
```

### Paso 2: Instalar Dependencias

```bash
pip install -e .
```

o si usas `uv`:
```bash
uv pip install -e .
```

### Paso 3: Iniciar Neo4j con Docker Compose

```bash
docker compose up -d
```

Verifica que Neo4j está corriendo:
```bash
docker compose ps
# Debería mostrar neo4j como "Up"
```

### Paso 4: Instalar y Ejecutar Ollama

**Descarga**: https://ollama.ai

**Iniciar servidor Ollama** (en otra terminal):
```bash
ollama serve
```

**En una tercera terminal, descargar modelo**:
```bash
ollama pull llama3.1
```

### Paso 5: Verificar Salud de la Aplicación

```bash
python src/cli.py health
```

Deberías ver una tabla como:
```
┏━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ field            ┃ value                  ┃
┡━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━┩
│ neo4j_connected  │ True                   │
│ episode_count    │ 0                      │
│ ollama_available │ True                   │
└──────────────────┴────────────────────────┘
```

## 📖 Guía de Uso - Casos de Uso Prácticos

### 📝 Caso 1: Agregar un Episodio de Memoria

**Descripción**: Almacenar una experiencia o información en la memoria con contexto semántico.

```bash
# Agregación simple
python src/cli.py add "Hoy aprendí sobre arquitectura de microservicios en la conferencia de Python"

# Con conceptos asociados
```
uv run src/cli.py add \
  "Implementé un sistema de caché distribuido con Redis" \
  --concept "caching" \
  --concept "distributed-systems" \
  --concept "performance"
```

En Windows (Powershell)

```
uv run src/cli.py add "Implementé un sistema de caché distribuido con Redis" --concept "caching" --concept "distributed-systems" --concept "performance"
```

# Múltiples episodios para crear una red semántica
uv run  src/cli.py add "REST es más simple y ampliamente soportado" --concept "api-design" --concept "rest"
uv run  src/cli.py add "GraphQL es más eficiente que REST para ciertos casos" --concept "api-design" --concept "graphql"
uv run  src/cli.py add "Usé GraphQL en mi proyecto de e-commerce" --concept "api-design" --concept "graphql" --concept "ecommerce"
```

**Resultado esperado**:
- Episodio encolado con ID único (UUID)
- Asincronamente procesado y persistido en Neo4j
- Automáticamente conectado a conceptos relacionados

---

### 🔍 Caso 2: Buscar en la Memoria

**Descripción**: Recuperar información relevante usando búsqueda híbrida (saliencia + PageRank).

```bash
# Búsqueda simple
uv run src/cli.py search "¿Cuáles son las mejores prácticas en diseño de APIs?"

# Con control de resultados
uv run  src/cli.py search "microservicios" --top-k 10

# Búsqueda temática
uv run  src/cli.py search "sistemas distribuidos" --top-k 5

# Búsqueda con contexto temporal
uv run  src/cli.py search "aprendizajes recientes sobre testing"
```

**Resultado esperado**: Tabla con episodios ordenados por relevancia (score):
```
┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━┓
┃ id                                      ┃ content                        ┃ score ┃
┡━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━┩
│ 550e8400-e29b-41d4-a716-446655440000   │ Hoy aprendí sobre arquitectura │ 0.8923 │
│ 550e8400-e29b-41d4-a716-446655440001   │ GraphQL es más eficiente...    │ 0.7241 │
└─────────────────────────────────────────┴────────────────────────────────┴────────┘
```

---

### 📊 Caso 3: Consultar Salud del Sistema

**Descripción**: Monitorear estado, conexiones y métricas del motor.

```bash
python src/cli.py health
```

**Información reportada**:
- Conexión a Neo4j
- Conexión a Ollama
- Cantidad total de episodios
- Cantidad de conceptos únicos
- Tamaño de cola de trabajo
- Estado del worker asincrónico

---

### 🔄 Caso 4: Ingestar Bundles OKF

**Descripción**: Importar conjuntos de datos estructurados (OKF - Open Knowledge Framework).

```bash
# Ingestión básica
python src/cli.py ingest-okf "./okf-bundles/dataset-2026-08.tar.gz"

# Con referencia de versión
python src/cli.py ingest-okf "./okf-bundles/dataset-2026-08.tar.gz" --ref "v2.0.1"

# Ingestión de múltiples bundles
python src/cli.py ingest-okf "./okf-bundles/batch-1/" --ref "batch-1"
python src/cli.py ingest-okf "./okf-bundles/batch-2/" --ref "batch-2"
```

**Resultado esperado**: Resumen de ingesta
```
┏━━━━━━━━━━━━━━━┳━━━━━━━┓
┃ field         ┃ value ┃
┡━━━━━━━━━━━━━━━╇━━━━━━━┩
│ imported      │ 1250  │
│ failed        │ 3     │
│ concepts_new  │ 127   │
│ relationships │ 3421  │
└───────────────┴───────┘
```

---

### ⚡ Caso 5: Reproducir Dead Letter Queue (DLQ)

**Descripción**: Reintentar episodios que fallaron durante el procesamiento.

```bash
# Ver episodios fallidos
python src/cli.py replay-dlq

# La herramienta automáticamente reintentar con backoff exponencial
```

**Archivo de DLQ**: `failed_episodes_dlq.jsonl`
- Cada línea es un episodio fallido en JSON
- Automáticamente limpiado después de reintentos exitosos

---

## 🧪 Ejecución de Tests

### Ejecutar todos los tests

```bash
pytest tests/ -v
```

### Ejecutar tests específicos

```bash
# Tests de configuration
pytest tests/test_config.py -v

# Tests de memory agent
pytest tests/test_memory_agent.py -v

# Tests de CLI
pytest tests/test_cli.py -v

# Solo tests de integración (requieren Neo4j corriendo)
pytest -m integration -v
```

### Con cobertura

```bash
pytest tests/ --cov=src --cov-report=html
open htmlcov/index.html  # En macOS
# o
start htmlcov/index.html  # En Windows
```

---

## 🛠️ Configuración Avanzada

### Archivo `.env` Personalizado

Crea `.env` en la raíz del proyecto para sobrescribir valores por defecto:

```env
# Neo4j
NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=tupassword

# Ollama
OLLAMA_HOST=http://localhost:11434
OLLAMA_MODEL=llama3.1

# Parámetros de saliencia
SALIENCE_S0=1.0
SALIENCE_LAMBDA=0.05

# Configuración de worker
QUEUE_MAXSIZE=10000
RETRY_MAX_ATTEMPTS=5
RETRY_BASE_DELAY=0.5

# Rutas
DLQ_PATH=failed_episodes_dlq.jsonl
OKF_CACHE_DIR=~/.cache/memory-engine/okf-bundles
```

### Parámetros Importantes

| Parámetro | Defecto | Descripción |
|-----------|---------|-------------|
| `SALIENCE_S0` | 1.0 | Saliencia inicial de un episodio |
| `SALIENCE_LAMBDA` | 0.05 | Factor de decaimiento exponencial (5% por unidad de tiempo) |
| `QUEUE_MAXSIZE` | 10000 | Máximo episodios en cola simultáneos |
| `RETRY_MAX_ATTEMPTS` | 5 | Reintentos máximos antes de DLQ |
| `RETRY_BASE_DELAY` | 0.5s | Delay inicial para backoff exponencial |

---

## 📦 Estructura del Proyecto

```
.
├── README.md                     # Este archivo
├── pyproject.toml               # Configuración de proyecto y dependencias
├── docker-compose.yml           # Configuración de Neo4j
├── requirements/
│   └── PRD.md                   # Documento de requisitos del producto
├── docs/
│   └── superpowers/
│       ├── plans/               # Planes de desarrollo
│       └── specs/               # Especificaciones técnicas
├── src/
│   ├── config.py               # Configuración centralizada (Pydantic)
│   ├── memory_agent.py         # Core: Neo4jMemoryAgent
│   ├── async_worker.py         # Worker asincrónico con batching
│   ├── cli.py                  # Interfaz CLI (Typer)
│   ├── mcp_server.py           # Servidor MCP (FastMCP)
│   └── okf_ingest.py           # Ingesta de bundles OKF
└── tests/
    ├── conftest.py             # Fixtures de pytest
    ├── test_config.py
    ├── test_memory_agent.py
    ├── test_async_worker.py
    ├── test_cli.py
    ├── test_mcp_server.py
    └── test_okf_ingest.py
```

---

## 🔌 Integración MCP (Modelo Context Protocol)

Para integrar la memoria en agentes de IA:

```bash
python src/mcp_server.py
```

Esto expone las siguientes herramientas MCP:

### `add_memory`
```json
{
  "content": "string - contenido del episodio",
  "concepts": ["list", "of", "concepts"]
}
```

### `retrieve_context`
```json
{
  "query": "string - búsqueda",
  "top_k": "int - cantidad de resultados (defecto: 5)"
}
```

### `force_consolidation`
```json
{
  "episode_ids": ["opcional - lista de IDs específicos"]
}
```

---

## 🐛 Troubleshooting

### ❌ Error: "Connection refused" (Neo4j)

```bash
# Verifica que Neo4j está corriendo
docker compose ps

# Reinicia si es necesario
docker compose down
docker compose up -d
```

### ❌ Error: "Connection refused" (Ollama)

```bash
# Verifica que Ollama está ejecutándose
ollama serve

# En otra terminal, valida disponibilidad
curl http://localhost:11434/api/tags
```

### ❌ Error: "Model not found"

```bash
# Descarga el modelo
ollama pull llama3.1

# Verifica modelos disponibles
ollama list
```

### ❌ Tests fallando

```bash
# Asegúrate de que Neo4j está corriendo
docker compose up -d

# Ejecuta con salida detallada
pytest tests/ -vv -s
```

---

## 📊 Monitoreo en Tiempo Real

### Acceder a Neo4j Browser

```
http://localhost:7474
Usuario: neo4j
Contraseña: localtest123
```

**Queries útiles**:
```cypher
-- Ver todos los episodios
MATCH (e:Episode) RETURN e LIMIT 10

-- Ver conceptos y sus conexiones
MATCH (c:Concept) RETURN c

-- Ver red relacional
MATCH (e:Episode)-[r:RELATED_TO]-(c:Concept) RETURN e, r, c LIMIT 20

-- Estadísticas
MATCH (e:Episode) RETURN COUNT(e) as total_episodes
MATCH (c:Concept) RETURN COUNT(c) as total_concepts
```

---

## 📈 Roadmap

- [ ] Consolidación automática por similitud semántica
- [ ] Exportación de memoria en múltiples formatos (JSON, RDF)
- [ ] Dashboard web para visualización
- [ ] Integración con LLMs remotos (OpenAI, Anthropic)
- [ ] Sincronización entre múltiples instancias

---

## 📝 Licencia

MIT

---

## 🤝 Contribuciones

Las contribuciones son bienvenidas. Por favor:

1. Crea una rama para tu feature (`git checkout -b feature/mi-feature`)
2. Commit tus cambios (`git commit -am 'Agrega feature'`)
3. Push a la rama (`git push origin feature/mi-feature`)
4. Abre un Pull Request

---

## 📞 Soporte

Para reportar bugs o solicitar features, abre un issue en el repositorio.

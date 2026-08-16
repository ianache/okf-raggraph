Documento de Requisitos de Producto (PRD): Motor de Memoria Dinámica y Razonamiento Continuo (MCP + CLI)
1. Visión General y Objetivos
 * Propósito: Construir un motor de memoria episódico-semántica desacoplado, asíncrono y persistente en Neo4j, ejecutable en local mediante Ollama y expuesto a agentes de IA mediante un servidor MCP (Model Context Protocol) y una CLI administrativa.
 * Objetivo de Rendimiento: Inserción episódica no bloqueante (< 1 ms en hilo principal) y búsquedas híbridas (saliencia dinámica + PageRank) < 50 ms.
 * Consumidores: Agentes de IA autónomos (vía protocolo MCP / stdio) y desarrolladores/operadores (vía CLI).
2. Módulos del Sistema y Arquitectura
┌────────────────────────────────────────────────────────┐
│              CONSUMIDORES / INTERFACES                │
│    ┌────────────────────┐    ┌────────────────────┐   │
│    │  Servidor MCP      │    │  CLI (Typer/Rich)  │   │
│    │  (FastMCP stdio)   │    │                    │   │
│    └─────────┬──────────┘    └─────────┬──────────┘   │
└──────────────┼─────────────────────────┼──────────────┘
               │                         │
               ▼                         ▼
┌────────────────────────────────────────────────────────┐
│               CORE ENGINE (Python)                     │
│    ┌──────────────────────────────────────────────┐    │
│    │             Neo4jMemoryAgent                 │    │
│    │  - Búsqueda Híbrida (Salience + PageRank)    │    │
│    │  - Inferencia Local (Ollama Client)          │    │
│    └──────────────────────┬───────────────────────┘    │
│                           │ Queue (RAM)                │
│                           ▼                            │
│    ┌──────────────────────────────────────────────┐    │
│    │     AsyncMemoryWorker (Background Thread)    │    │
│    │  - Batch UNWIND      - DLQ File Backup       │    │
│    │  - Consolidación     - GDS PageRank Refresh  │    │
│    └──────────────────────┬───────────────────────┘    │
└───────────────────────────┼────────────────────────────┘
                            │ Bolt Protocol
                            ▼
┌────────────────────────────────────────────────────────┐
│                   INFRAESTRUCTURA                      │
│     ┌────────────────────────────────────────────┐     │
│     │   Neo4j (Graph DB + GDS Plugin)            │     │
│     └────────────────────────────────────────────┘     │
└────────────────────────────────────────────────────────┘

3. Especificaciones Técnicas e Interfaces
| Componente | Tecnología / Librería | Función Principal |
|---|---|---|
| Persistencia Principal | Neo4j 5.x + Graph Data Science (GDS) | Almacenamiento de nodos :Episode y :Concept con cálculo de PageRank. |
| Inferencia LLM | Ollama (llama3.1 / nemotron-3-nano) | Abstracción de eventos episódicos a reglas semánticas y razonamiento estructurado. |
| Servidor MCP | mcp[cli] / FastMCP | Exposición de Tools (add_memory, retrieve_context) y Resources (memory://health). |
| CLI Administrativa | typer, rich | Comandos add, search, health, replay-dlq. |
| Desacoplamiento | queue.Queue + threading.Thread | Desacoplamiento de I/O de red con políticas de reintento exponencial y Jitter. |
4. Historias de Usuario e Instrucciones para Codex / Superpowers
EP-01: Core del Agente y Búsqueda Híbrida
 * Como Agente de IA,
 * Quiero consultar recuerdos relevantes mediante un score híbrido S(t) + \text{PageRank},
 * Para recibir contexto que combine eventos recientes y conceptos estructuralmente centrales.
> Instrucción para Codex / Superpowers:
> Implementa en src/memory_agent.py la clase Neo4jMemoryAgent. Debe incluir el cálculo de saliencia temporal exponencial S(t) = S_0 \cdot e^{-\lambda \Delta t} y la consulta Cypher híbrida con coalesce(c.globalRelevance, 0.0).
> 
EP-02: Cola Asíncrona, Resiliencia y DLQ
 * Como Sistema de Memoria,
 * Quiero procesar escrituras en lote mediante UNWIND y reintentos exponenciales,
 * Para evitar bloquear la respuesta del agente ante fallos de conexión o latencia de red.
> Instrucción para Codex / Superpowers:
> Crea src/async_worker.py con una clase AsyncMemoryWorker que consuma de queue.Queue. Implementa la función execute_batch_with_backoff con 5 reintentos, backoff exponencial y jitter, volcando los eventos fallidos en failed_episodes_dlq.jsonl.
> 
EP-03: Servidor MCP y CLI Administrativa
 * Como Cliente MCP (Claude Desktop / Cursor) o Administrador de Sistemas,
 * Quiero interactuar con la memoria mediante protocolo stdio o terminal de comandos,
 * Para integrar la memoria en flujos multimodelo y auditar la salud del grafo.
> Instrucción para Codex / Superpowers:
> Implementa src/mcp_server.py utilizando FastMCP exponiendo las herramientas add_memory, retrieve_context, force_consolidation y el recurso memory://health. Implementa src/cli.py usando typer y rich para formatear los resultados en tablas.
> 
5. Criterios de Aceptación y Pruebas
# 1. Pruebas Unitarias de Integración (PyTest)
pytest tests/ -v --cov=src

# 2. Verificación de Health Check via CLI
python src/cli.py health

# 3. Validación de Protocolo MCP (Stdio Inspector)
npx @modelcontextprotocol/inspector python src/mcp_server.py

 * CR-01 (Latencia): El método add_episode_async() debe retornar en menos de 1 ms.
 * CR-02 (Tolerancia a Fallos): Al detener el contenedor de Neo4j, las escrituras deben ir a la DLQ sin lanzar excepciones en la CLI o el Servidor MCP.
 * CR-03 (Recuperación DLQ): Al ejecutar python src/cli.py replay-dlq, los registros del archivo JSONL deben insertarse en Neo4j y el archivo debe quedar limpio.
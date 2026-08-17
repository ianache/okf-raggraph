## Task 1: Project scaffolding & config

**Files:**
- Create: `pyproject.toml`
- Create: `docker-compose.yml`
- Create: `.env.example`
- Create: `src/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces: `Settings` (pydantic-settings `BaseSettings` subclass) with fields: `neo4j_uri: str`, `neo4j_user: str`, `neo4j_password: str`, `ollama_host: str`, `ollama_model: str`, `salience_s0: float`, `salience_lambda: float`, `dlq_path: str`, `queue_maxsize: int`, `retry_max_attempts: int`, `retry_base_delay: float`, `okf_cache_dir: str`, `pagerank_relationship_type: str`. All later tasks import `Settings` from `src.config`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_config.py
import os

from src.config import Settings


def test_settings_defaults():
    settings = Settings(_env_file=None)
    assert settings.neo4j_uri == "bolt://localhost:7687"
    assert settings.neo4j_user == "neo4j"
    assert settings.ollama_host == "http://localhost:11434"
    assert settings.ollama_model == "llama3.1"
    assert settings.salience_s0 == 1.0
    assert settings.salience_lambda == 0.05
    assert settings.dlq_path == "failed_episodes_dlq.jsonl"
    assert settings.retry_max_attempts == 5
    assert settings.pagerank_relationship_type == "RELATED_TO"


def test_settings_env_override(monkeypatch):
    monkeypatch.setenv("NEO4J_URI", "bolt://otherhost:7687")
    monkeypatch.setenv("OLLAMA_MODEL", "nemotron-3-nano")
    settings = Settings(_env_file=None)
    assert settings.neo4j_uri == "bolt://otherhost:7687"
    assert settings.ollama_model == "nemotron-3-nano"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_config.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.config'` (or `src` has no `__init__.py` yet — that's fine, pytest with rootdir-relative imports works via `pyproject.toml`'s `[tool.pytest.ini_options]` `pythonpath`).

- [ ] **Step 3: Create pyproject.toml**

```toml
[project]
name = "memory-engine"
version = "0.1.0"
description = "Dynamic episodic-semantic memory engine with MCP + CLI interfaces"
requires-python = ">=3.11"
dependencies = [
    "neo4j>=5.0",
    "ollama>=0.3",
    "mcp>=1.0",
    "typer>=0.12",
    "rich>=13.0",
    "pydantic-settings>=2.0",
    "pyyaml>=6.0",
]

[dependency-groups]
dev = [
    "pytest>=8.0",
    "pytest-cov>=5.0",
]

[tool.pytest.ini_options]
pythonpath = ["."]
markers = [
    "integration: requires a running docker-compose Neo4j instance",
]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src"]
```

- [ ] **Step 4: Create docker-compose.yml**

```yaml
services:
  neo4j:
    image: neo4j:5-community
    ports:
      - "7474:7474"
      - "7687:7687"
    environment:
      NEO4J_AUTH: neo4j/localtest123
      NEO4J_PLUGINS: '["graph-data-science"]'
      NEO4J_dbms_security_procedures_unrestricted: gds.*
    volumes:
      - neo4j_data:/data

volumes:
  neo4j_data:
```

- [ ] **Step 5: Create .env.example**

```bash
NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=localtest123
OLLAMA_HOST=http://localhost:11434
OLLAMA_MODEL=llama3.1
SALIENCE_S0=1.0
SALIENCE_LAMBDA=0.05
DLQ_PATH=failed_episodes_dlq.jsonl
QUEUE_MAXSIZE=10000
RETRY_MAX_ATTEMPTS=5
RETRY_BASE_DELAY=0.5
OKF_CACHE_DIR=~/.cache/memory-engine/okf-bundles
PAGERANK_RELATIONSHIP_TYPE=RELATED_TO
```

- [ ] **Step 6: Write src/config.py**

```python
# src/config.py
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "localtest123"

    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "llama3.1"

    salience_s0: float = 1.0
    salience_lambda: float = 0.05

    dlq_path: str = "failed_episodes_dlq.jsonl"
    queue_maxsize: int = 10_000
    retry_max_attempts: int = 5
    retry_base_delay: float = 0.5

    okf_cache_dir: str = "~/.cache/memory-engine/okf-bundles"

    pagerank_relationship_type: str = "RELATED_TO"
```

- [ ] **Step 7: Run test to verify it passes**

Run: `uv sync && uv run pytest tests/test_config.py -v`
Expected: PASS (2 tests)

- [ ] **Step 8: Commit**

```bash
git add pyproject.toml docker-compose.yml .env.example src/config.py tests/test_config.py
git commit -m "feat: add project scaffolding, docker-compose, and Settings config"
```

---


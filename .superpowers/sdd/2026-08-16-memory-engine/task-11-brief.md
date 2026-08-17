## Task 11: CLI — add, search, health, replay-dlq

**Files:**
- Create: `src/cli.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: `Neo4jMemoryAgent`, `AsyncMemoryWorker`, `build_health_report` from Tasks 2-10.
- Produces: Typer `app` in `src/cli.py`, with commands `add`, `search`, `health`, `replay-dlq`. Task 15 adds `ingest-okf`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_cli.py
import queue

from typer.testing import CliRunner

import src.cli as cli_module
from src.async_worker import AsyncMemoryWorker
from src.config import Settings
from src.memory_agent import Neo4jMemoryAgent

runner = CliRunner()


def build_context(fake_driver):
    settings = Settings(_env_file=None)
    q = queue.Queue()
    agent = Neo4jMemoryAgent(settings, q, driver=fake_driver)
    worker = AsyncMemoryWorker(settings, q, driver=fake_driver)
    return agent, worker


def test_add_command_prints_episode_id(fake_driver, monkeypatch):
    agent, worker = build_context(fake_driver)
    monkeypatch.setattr(cli_module, "get_agent_and_worker", lambda: (agent, worker))

    result = runner.invoke(cli_module.app, ["add", "remember this"])

    assert result.exit_code == 0
    assert "ep-" in result.stdout


def test_search_command_prints_table(fake_driver, monkeypatch):
    fake_driver.session_obj._run_results = [
        {"id": "ep-1", "content": "match", "timestamp": "2026-08-16T00:00:00+00:00", "score": 1.0}
    ]
    agent, worker = build_context(fake_driver)
    monkeypatch.setattr(cli_module, "get_agent_and_worker", lambda: (agent, worker))

    result = runner.invoke(cli_module.app, ["search", "match"])

    assert result.exit_code == 0
    assert "ep-1" in result.stdout


def test_health_command_prints_status(fake_driver, monkeypatch):
    agent, worker = build_context(fake_driver)
    monkeypatch.setattr(cli_module, "get_agent_and_worker", lambda: (agent, worker))

    result = runner.invoke(cli_module.app, ["health"])

    assert result.exit_code == 0
    assert "neo4j_connected" in result.stdout


def test_replay_dlq_command_prints_summary(tmp_path, fake_driver, monkeypatch):
    agent, worker = build_context(fake_driver)
    worker.dlq_path = tmp_path / "missing.jsonl"
    monkeypatch.setattr(cli_module, "get_agent_and_worker", lambda: (agent, worker))

    result = runner.invoke(cli_module.app, ["replay-dlq"])

    assert result.exit_code == 0
    assert "replayed" in result.stdout


def test_search_command_reports_neo4j_outage_without_raising(fake_driver, monkeypatch):
    agent, worker = build_context(fake_driver)

    def boom(*args, **kwargs):
        raise RuntimeError("neo4j down")

    monkeypatch.setattr(agent, "retrieve_context", boom)
    monkeypatch.setattr(cli_module, "get_agent_and_worker", lambda: (agent, worker))

    result = runner.invoke(cli_module.app, ["search", "anything"])

    assert result.exit_code == 1
    assert result.exception is None
    assert "search unavailable" in result.stdout
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_cli.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.cli'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/cli.py
from __future__ import annotations

import sys
from pathlib import Path

# See src/mcp_server.py for why this is here: makes `from src.X import Y`
# resolve when this file is run directly as `python src/cli.py` (the
# PRD's literal command), not only when imported as `src.cli` under pytest.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import queue

import typer
from rich.console import Console
from rich.table import Table

from src.async_worker import AsyncMemoryWorker
from src.config import Settings
from src.memory_agent import Neo4jMemoryAgent
from src.mcp_server import build_health_report

app = typer.Typer(help="memory-engine administrative CLI")
console = Console()


def get_agent_and_worker() -> tuple[Neo4jMemoryAgent, AsyncMemoryWorker]:
    settings = Settings()
    shared_queue: "queue.Queue" = queue.Queue(maxsize=settings.queue_maxsize)
    agent = Neo4jMemoryAgent(settings, shared_queue)
    worker = AsyncMemoryWorker(settings, shared_queue)
    return agent, worker


@app.command()
def add(content: str, concept: list[str] = typer.Option(None, "--concept", "-c")) -> None:
    agent, _ = get_agent_and_worker()
    episode_id = agent.add_episode_async(content, concepts=concept or None)
    console.print(f"Queued episode [bold green]{episode_id}[/bold green]")


@app.command()
def search(query: str, top_k: int = typer.Option(5, "--top-k")) -> None:
    agent, _ = get_agent_and_worker()
    try:
        results = agent.retrieve_context(query, top_k)
    except Exception as exc:
        console.print(f"[bold red]search unavailable:[/bold red] {exc}")
        raise typer.Exit(code=1)
    table = Table(title="retrieve_context results")
    table.add_column("id")
    table.add_column("content")
    table.add_column("score")
    for row in results:
        table.add_row(row["id"], row["content"], f"{row['score']:.4f}")
    console.print(table)


@app.command()
def health() -> None:
    agent, worker = get_agent_and_worker()
    report = build_health_report(agent, worker)
    table = Table(title="memory-engine health")
    table.add_column("field")
    table.add_column("value")
    for key, value in report.items():
        table.add_row(key, str(value))
    console.print(table)


@app.command(name="replay-dlq")
def replay_dlq() -> None:
    _, worker = get_agent_and_worker()
    summary = worker.replay_dlq()
    console.print(f"replayed={summary['replayed']} remaining={summary['remaining']}")


if __name__ == "__main__":
    app()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_cli.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/cli.py tests/test_cli.py
git commit -m "feat: add Typer/Rich CLI (add, search, health, replay-dlq)"
```

---


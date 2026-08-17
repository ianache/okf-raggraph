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
from src.okf_ingest import ingest_okf_bundle

app = typer.Typer(help="memory-engine administrative CLI")
console = Console()


def get_agent_and_worker() -> tuple[Neo4jMemoryAgent, AsyncMemoryWorker]:
    settings = Settings()
    shared_queue: "queue.Queue" = queue.Queue(maxsize=settings.queue_maxsize)
    agent = Neo4jMemoryAgent(settings, shared_queue)
    try:
        agent.ensure_schema()
    except Exception:
        pass
    worker = AsyncMemoryWorker(settings, shared_queue)
    return agent, worker


@app.command()
def add(content: str, concept: list[str] = typer.Option(None, "--concept", "-c")) -> None:
    agent, worker = get_agent_and_worker()
    episode_id = agent.add_episode_async(content, concepts=concept or None)
    batch = worker._drain_batch()
    if batch:
        worker._process_batch(batch)
    console.print(f"Queued and processed episode [bold green]{episode_id}[/bold green]")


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


@app.command(name="ingest-okf")
def ingest_okf(source: str, ref: str = typer.Option(None, "--ref")) -> None:
    agent, _ = get_agent_and_worker()
    try:
        summary = ingest_okf_bundle(source, agent.settings, agent._driver, ref)
    except Exception as exc:
        console.print(f"[bold red]ingest-okf failed:[/bold red] {exc}")
        raise typer.Exit(code=1)
    table = Table(title="OKF ingestion summary")
    table.add_column("field")
    table.add_column("value")
    for key, value in summary.items():
        table.add_row(key, str(value))
    console.print(table)


@app.command(name="replay-dlq")
def replay_dlq() -> None:
    _, worker = get_agent_and_worker()
    summary = worker.replay_dlq()
    console.print(f"replayed={summary['replayed']} remaining={summary['remaining']}")


if __name__ == "__main__":
    app()

## Task 15: Wire ingest_okf_bundle into MCP tool + CLI command

**Files:**
- Modify: `src/okf_ingest.py`
- Modify: `src/mcp_server.py`
- Modify: `src/cli.py`
- Test: `tests/test_okf_ingest.py`, `tests/test_mcp_server.py`, `tests/test_cli.py`

**Interfaces:**
- Produces: `ingest_okf_bundle(source: str, settings: Settings, driver, ref: str | None = None) -> dict` in `src/okf_ingest.py`; MCP tool `ingest_okf_bundle`; CLI command `ingest-okf`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_okf_ingest.py (append)
from src.config import Settings
from src.okf_ingest import ingest_okf_bundle


def test_ingest_okf_bundle_uses_local_path_directly(tmp_path, fake_driver):
    write(tmp_path / "a.md", "---\ntype: Metric\ntitle: A\n---\nno links")
    settings = Settings(_env_file=None, okf_cache_dir=str(tmp_path / "cache"))

    summary = ingest_okf_bundle(str(tmp_path), settings, fake_driver)

    assert summary["concepts_ingested"] == 1
```

```python
# tests/test_mcp_server.py (append)
from src.okf_ingest import ingest_okf_bundle_tool


def test_ingest_okf_bundle_tool_wraps_ingest_bundle(tmp_path, fake_driver, monkeypatch):
    from src.config import Settings

    settings = Settings(_env_file=None, okf_cache_dir=str(tmp_path / "cache"))
    monkeypatch.setattr(
        "src.okf_ingest.ingest_bundle",
        lambda bundle_path, driver: {"concepts_ingested": 1, "edges_created": 0, "skipped": 0},
    )

    result = ingest_okf_bundle_tool(settings, fake_driver, str(tmp_path))

    assert result["status"] == "ok"
    assert result["summary"]["concepts_ingested"] == 1
```

```python
# tests/test_cli.py (append)
def test_ingest_okf_command_prints_summary(tmp_path, fake_driver, monkeypatch):
    agent, worker = build_context(fake_driver)
    monkeypatch.setattr(cli_module, "get_agent_and_worker", lambda: (agent, worker))
    monkeypatch.setattr(
        "src.cli.ingest_okf_bundle",
        lambda source, settings, driver, ref=None: {"concepts_ingested": 3, "edges_created": 1, "skipped": 0},
    )

    result = runner.invoke(cli_module.app, ["ingest-okf", str(tmp_path)])

    assert result.exit_code == 0
    assert "concepts_ingested" in result.stdout


def test_ingest_okf_command_reports_failure_without_raising(tmp_path, fake_driver, monkeypatch):
    agent, worker = build_context(fake_driver)
    monkeypatch.setattr(cli_module, "get_agent_and_worker", lambda: (agent, worker))

    def boom(source, settings, driver, ref=None):
        raise RuntimeError("bundle not found")

    monkeypatch.setattr("src.cli.ingest_okf_bundle", boom)

    result = runner.invoke(cli_module.app, ["ingest-okf", str(tmp_path)])

    assert result.exit_code == 1
    # See Task 11's identical note: click's CliRunner always sets
    # result.exception to the SystemExit for any non-zero exit code, even
    # a deliberate typer.Exit(1) -- assert it's that controlled SystemExit,
    # not an unhandled exception leaking past the try/except.
    assert isinstance(result.exception, SystemExit)
    assert "ingest-okf failed" in result.stdout
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_okf_ingest.py tests/test_mcp_server.py tests/test_cli.py -k "ingest_okf" -v`
Expected: FAIL — `ingest_okf_bundle`, `ingest_okf_bundle_tool`, and the CLI `ingest-okf` command don't exist yet.

- [ ] **Step 3: Implement ingest_okf_bundle in src/okf_ingest.py**

```python
# src/okf_ingest.py (add at bottom, after ingest_bundle)
def ingest_okf_bundle(source: str, settings, driver, ref: str | None = None) -> dict:
    cache_dir = Path(settings.okf_cache_dir).expanduser()
    bundle_path = resolve_bundle_path(source, cache_dir, ref)
    return ingest_bundle(bundle_path, driver)


def ingest_okf_bundle_tool(settings, driver, source: str, ref: str | None = None) -> dict:
    try:
        summary = ingest_okf_bundle(source, settings, driver, ref)
        return {"status": "ok", "summary": summary}
    except Exception as exc:
        return {"status": "error", "message": str(exc)}
```

- [ ] **Step 4: Wire the MCP tool in src/mcp_server.py**

```python
# src/mcp_server.py (add import at top)
from src.okf_ingest import ingest_okf_bundle_tool
```

```python
# src/mcp_server.py (add inside build_server, alongside the other @mcp.tool() functions)
    @mcp.tool()
    def ingest_okf_bundle(source: str, ref: str | None = None) -> dict[str, Any]:
        return ingest_okf_bundle_tool(agent.settings, agent._driver, source, ref)
```

- [ ] **Step 5: Wire the CLI command in src/cli.py**

```python
# src/cli.py (add import at top)
from src.okf_ingest import ingest_okf_bundle
```

```python
# src/cli.py (add command)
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
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `uv run pytest tests/ -v`
Expected: PASS (full suite so far)

- [ ] **Step 7: Commit**

```bash
git add src/okf_ingest.py src/mcp_server.py src/cli.py tests/test_okf_ingest.py tests/test_mcp_server.py tests/test_cli.py
git commit -m "feat: expose OKF ingestion via MCP tool and ingest-okf CLI command"
```

---


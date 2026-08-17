## Task 14: OKF ingestion — git URL support

**Files:**
- Modify: `src/okf_ingest.py`
- Test: `tests/test_okf_ingest.py`

**Interfaces:**
- Produces: `is_git_url(source: str) -> bool`, `resolve_bundle_path(source: str, cache_dir: Path, ref: str | None = None) -> Path`. Consumed by Task 15's `ingest_okf_bundle`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_okf_ingest.py (append)
from unittest.mock import call

from src.okf_ingest import is_git_url, resolve_bundle_path


def test_is_git_url_detects_https_and_git_suffix():
    assert is_git_url("https://github.com/acme/bundle.git") is True
    assert is_git_url("git@github.com:acme/bundle.git") is True
    assert is_git_url("/local/path/to/bundle") is False


def test_resolve_bundle_path_returns_local_path_unchanged(tmp_path):
    local = tmp_path / "bundle"
    local.mkdir()

    resolved = resolve_bundle_path(str(local), tmp_path / "cache")

    assert resolved == local


def test_resolve_bundle_path_clones_git_url(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "src.okf_ingest.subprocess.run",
        lambda args, **kwargs: calls.append(args),
    )
    cache_dir = tmp_path / "cache"

    resolved = resolve_bundle_path("https://github.com/acme/bundle.git", cache_dir, ref="v1.0")

    assert resolved == cache_dir / "bundle"
    assert calls[0][:2] == ["git", "clone"]
    assert calls[-1] == ["git", "-C", str(resolved), "checkout", "v1.0"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_okf_ingest.py -k "git_url or resolve_bundle_path" -v`
Expected: FAIL with `ImportError: cannot import name 'is_git_url'`

- [ ] **Step 3: Implement git URL resolution**

```python
# src/okf_ingest.py (add imports at top)
import subprocess
from urllib.parse import urlparse
```

```python
# src/okf_ingest.py (add functions)
def is_git_url(source: str) -> bool:
    if source.endswith(".git"):
        return True
    parsed = urlparse(source)
    return parsed.scheme in ("http", "https", "git", "ssh")


def resolve_bundle_path(source: str, cache_dir: Path, ref: str | None = None) -> Path:
    if not is_git_url(source):
        return Path(source)
    repo_name = Path(urlparse(source).path).stem or "bundle"
    if not repo_name or repo_name == ".":
        repo_name = source.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
    target = cache_dir / repo_name
    cache_dir.mkdir(parents=True, exist_ok=True)
    if target.exists():
        subprocess.run(["git", "-C", str(target), "fetch", "--all"], check=True)
    else:
        subprocess.run(["git", "clone", source, str(target)], check=True)
    if ref:
        subprocess.run(["git", "-C", str(target), "checkout", ref], check=True)
    return target
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_okf_ingest.py -v`
Expected: PASS (all tests so far)

- [ ] **Step 5: Commit**

```bash
git add src/okf_ingest.py tests/test_okf_ingest.py
git commit -m "feat: support git URLs as OKF bundle sources"
```

---


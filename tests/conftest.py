from unittest.mock import MagicMock

import pytest


class FakeSession:
    def __init__(self, run_results=None, run_side_effect=None):
        self.queries: list[tuple[str, dict]] = []
        self._run_results = run_results or []
        self._run_side_effect = run_side_effect

    def run(self, query, parameters=None, **kwargs):
        params = parameters or {}
        params.update(kwargs)
        self.queries.append((query, params))
        if self._run_side_effect is not None:
            effect = self._run_side_effect
            if isinstance(effect, Exception):
                raise effect
            if callable(effect):
                return effect(query, params)
        result = MagicMock()
        result.__iter__ = lambda self_: iter(self._run_results)
        result.single = lambda: (self._run_results[0] if self._run_results else None)
        return result

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeDriver:
    def __init__(self, run_results=None, run_side_effect=None):
        self.session_obj = FakeSession(run_results=run_results, run_side_effect=run_side_effect)

    def session(self):
        return self.session_obj

    def close(self):
        pass


@pytest.fixture
def fake_driver():
    return FakeDriver()

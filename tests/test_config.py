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

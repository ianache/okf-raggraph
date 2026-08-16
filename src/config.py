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

"""All settings, read from SOMA_* environment variables (or backend/.env)."""
from functools import lru_cache
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://soma:soma@localhost:5432/soma"

    auth_secret_key: str = "change-me-in-production"
    auth_token_ttl_seconds: int = 60 * 60 * 24 * 7

    # Origins allowed to call the API from a browser. Set as a JSON list in the env,
    # e.g. SOMA_CORS_ORIGINS='["http://localhost:5173","https://soma.example.com"]'
    cors_origins: list[str] = ["http://localhost:5173"]

    llm_base_url: str = "http://localhost:8001/v1"
    llm_api_key: str = ""
    llm_model: str = "default"
    llm_backend: str = "local"
    llm_azure_deployment: str = ""

    # Optional MCP servers to launch and expose as tools (see app/tools/mcp_client.py). No file = none.
    mcp_config_path: str = "./data/mcp_servers.json"

    data_dir: str = "./data"
    skills_dir: str = "./data/skills"
    retrospects_dir: str = "./data/retrospects"
    memories_dir: str = "./data/memories"
    workspaces_dir: str = "./data/workspaces"

    scheduler_poll_interval_seconds: int = 30

    max_concurrent_tasks_per_run: int = 4
    max_tool_rounds: int = 12
    repair_tier1_retries: int = 2
    repair_tier2_retries: int = 2
    max_replans_per_run: int = 2
    context_token_limit: int = 256000
    context_reserved_tokens: int = 20000

    class Config:
        env_file = ".env"
        env_prefix = "SOMA_"


@lru_cache
def get_settings() -> Settings:
    return Settings()

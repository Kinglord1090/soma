"""Works out which model settings apply: environment defaults plus the user's own overrides."""
from dataclasses import dataclass, replace

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.token_budget import PromptCap
from app.config import get_settings
from app.models import UserSettings


@dataclass
class ResolvedLLMConfig:
    backend: str
    base_url: str
    api_key: str
    model: str
    temperature: float = 0.1
    max_tokens: int = 32768
    timeout: int = 300
    retries: int = 3
    supports_temperature: bool = True
    use_max_completion_tokens: bool = False
    azure_deployment: str = ""
    json_strict_schema: bool = True
    json_mode: bool = True
    json_repair_attempts: int = 2
    planner_model: str | None = None
    validator_model: str | None = None
    executor_model: str | None = None
    prompt_cap: PromptCap | None = None  # set per run; shared by every role's copy of this config

    def for_role(self, role: str) -> "ResolvedLLMConfig":
        role_model = getattr(self, f"{role}_model", None)
        return replace(self, model=role_model) if role_model else self


def _from_env() -> ResolvedLLMConfig:
    s = get_settings()
    is_azure = s.llm_backend == "azure_openai"
    return ResolvedLLMConfig(
        backend=s.llm_backend, base_url=s.llm_base_url, api_key=s.llm_api_key, model=s.llm_model,
        azure_deployment=s.llm_azure_deployment,
        supports_temperature=not is_azure, use_max_completion_tokens=is_azure,
        json_strict_schema=not is_azure,
    )


async def resolve_provider_setting(db: AsyncSession, user_id: str, key: str, default):
    row = await db.get(UserSettings, user_id)
    v = (row.values if row else {}) or {}
    if not v:
        return default
    prefix = "azure" if v.get("provider") == "azure" else "local"
    return v.get(f"{prefix}_{key}", v.get(key, default))


async def resolve_llm_config(db: AsyncSession, user_id: str) -> ResolvedLLMConfig:
    config = _from_env()
    row = await db.get(UserSettings, user_id)
    if row is None:
        return config
    v = row.values or {}
    if not v:
        if row.api_key:
            config = replace(config, api_key=row.api_key)
        return config
    is_azure_selected = v.get("provider") == "azure"
    prefix = "azure" if is_azure_selected else "local"

    def pv(key, default):
        return v.get(f"{prefix}_{key}", v.get(key, default))

    config = replace(
        config,
        backend="azure_openai" if is_azure_selected else v.get("provider", config.backend),
        base_url=(v.get("azure_base_url") if is_azure_selected else v.get("local_base_url")) or config.base_url,
        model=(v.get("azure_model") if is_azure_selected else v.get("local_model")) or config.model,
        temperature=pv("temperature", config.temperature),
        max_tokens=pv("max_tokens", config.max_tokens),
        timeout=pv("timeout", config.timeout),
        retries=pv("retries", config.retries),
        supports_temperature=pv("supports_temperature", config.supports_temperature),
        use_max_completion_tokens=pv("use_max_completion_tokens", config.use_max_completion_tokens),
        azure_deployment=v.get("azure_deployment") or config.azure_deployment,
        json_strict_schema=pv("json_strict_schema", config.json_strict_schema),
        json_mode=pv("json_mode", config.json_mode),
        json_repair_attempts=pv("json_repair_attempts", config.json_repair_attempts),
        planner_model=pv("planner_model", None) or None,
        validator_model=pv("validator_model", None) or None,
        executor_model=pv("executor_model", None) or None,
    )
    if row.api_key:
        config = replace(config, api_key=row.api_key)
    return config

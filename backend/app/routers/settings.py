"""Per-user model and behavior settings."""
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings as get_env_settings
from app.database import get_db
from app.models import User, UserSettings
from app.routers.auth import get_current_user

router = APIRouter(prefix="/api/settings", tags=["settings"])

_PROVIDER_SPECIFIC_KEYS = [
    "temperature", "max_tokens", "timeout", "retries",
    "json_mode", "json_strict_schema", "supports_temperature", "use_max_completion_tokens",
    "input_cost_per_1m", "output_cost_per_1m",
    "planner_model", "validator_model", "executor_model",
    "json_repair_attempts", "executor_max_retries", "retrospect_top_k",
    "task_repair_attempts", "max_replans_per_run",
    "convert_cost_to_inr", "usd_to_inr_rate",
]

_PROVIDER_KEY_DEFAULTS = {
    "temperature": 0.1,
    "max_tokens": 32768,
    "timeout": 300,
    "retries": 2,
    "json_mode": True,
    "input_cost_per_1m": 0.10,   # USD per 1M input tokens
    "output_cost_per_1m": 0.50,  # USD per 1M output tokens
    "planner_model": "",
    "validator_model": "",
    "executor_model": "",
    "json_repair_attempts": 2,
    "executor_max_retries": 2,
    "retrospect_top_k": 3,
    "task_repair_attempts": 2,
    "max_replans_per_run": 2,
    "convert_cost_to_inr": True,
    "usd_to_inr_rate": 87.0,
}


def _env_backed_defaults() -> dict:
    s = get_env_settings()
    is_azure = s.llm_backend == "azure_openai"
    result = {
        "provider": "azure" if is_azure else s.llm_backend,
        "local_model": s.llm_model if not is_azure else "default",
        "local_base_url": s.llm_base_url if not is_azure else "http://localhost:8001/v1",
        "azure_model": s.llm_model if is_azure else "",
        "azure_base_url": s.llm_base_url if is_azure else "",
        "azure_deployment": s.llm_azure_deployment,
    }
    for key in _PROVIDER_SPECIFIC_KEYS:
        base = _PROVIDER_KEY_DEFAULTS.get(key)
        result[f"local_{key}"] = base
        result[f"azure_{key}"] = base
    result["local_supports_temperature"] = True
    result["azure_supports_temperature"] = False
    result["local_use_max_completion_tokens"] = False
    result["azure_use_max_completion_tokens"] = True
    result["local_json_strict_schema"] = True
    result["azure_json_strict_schema"] = False
    return result


async def _get_or_create(db: AsyncSession, user_id: str) -> UserSettings:
    row = await db.get(UserSettings, user_id)
    if not row:
        row = UserSettings(user_id=user_id, values={}, api_key="")
        db.add(row)
        await db.commit()
    return row


@router.get("")
async def get_settings(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    row = await _get_or_create(db, user.id)
    return {**_env_backed_defaults(), **row.values}


@router.patch("")
async def update_settings(payload: dict, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    row = await _get_or_create(db, user.id)
    api_key = payload.pop("api_key", None)
    row.values = {**row.values, **payload}
    if api_key:
        row.api_key = api_key
    await db.commit()
    return {**_env_backed_defaults(), **row.values}


@router.post("/reset")
async def reset_settings(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    row = await _get_or_create(db, user.id)
    row.values = {}
    row.api_key = ""
    await db.commit()
    return {**_env_backed_defaults()}

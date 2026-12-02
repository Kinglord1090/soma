"""Pydantic request and response bodies for the API."""
from pydantic import BaseModel, Field


class RegisterIn(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=8, max_length=128)


class LoginIn(BaseModel):
    username: str
    password: str


class ChatCreateIn(BaseModel):
    title: str | None = None


class ChatOut(BaseModel):
    id: str
    title: str
    is_summarized: bool


class MemoryIn(BaseModel):
    title: str
    body: str


class MemoryOut(BaseModel):
    id: str
    title: str
    char_count: int


class ScheduledJobCreateIn(BaseModel):
    prompt: str
    schedule_description: str = ""
    mode: str
    run_at: str | None = None
    frequency: str | None = None
    hour_utc: int | None = None
    minute_utc: int | None = None
    days_of_week: list[int] | None = None
    day_of_month: int | None = None
    end_at: str | None = None


class ScheduledJobOut(BaseModel):
    id: str
    prompt: str
    schedule_expr: str | None
    run_at: str | None
    end_at: str | None
    schedule_description: str
    enabled: bool
    next_trigger_at: str | None


class SkillOut(BaseModel):
    id: str
    name: str
    tags: list[str]
    source: str
    approved: bool


class SkillDraftIn(BaseModel):
    prompt: str

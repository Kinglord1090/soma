"""Chats, messages, runs, the live event stream and context controls."""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import delete as sa_delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import database
from app.config import get_settings
from app.database import get_db
from app.models import Chat, PlanVersion, Run, RunTrigger, ScheduledJob, TaskRecord, TaskStatus, ToolCall, ValidationAttempt
from app.routers.auth import get_current_user
from app.runtime.context import assemble_chat_history, context_breakdown, context_budget, drop_older_context, estimate_tokens, summarize_chat_history
from app.runtime.control import resolve_wait
from app.runtime.engine import cancel_run, spawn_run
from app.schemas import ChatCreateIn, ChatOut
from app import sse

router = APIRouter(prefix="/api/chats", tags=["chats"])
settings = get_settings()


def _title_from_prompt(prompt: str, max_len: int = 48) -> str:
    single_line = " ".join(prompt.split())
    if len(single_line) <= max_len:
        return single_line or "New chat"
    truncated = single_line[:max_len]
    last_space = truncated.rfind(" ")
    if last_space > max_len * 0.5:
        truncated = truncated[:last_space]
    return truncated.rstrip(",.;:") + "…"


async def _own_chat(db: AsyncSession, chat_id: str, user) -> Chat:
    chat = await db.get(Chat, chat_id)
    if not chat or chat.user_id != user.id:
        raise HTTPException(404, "chat not found")
    return chat


class SendMessageIn(BaseModel):
    content: str


class RespondByChatIn(BaseModel):
    task_id: int
    kind: str
    approved: bool | None = None
    answer: str | None = None
    run_id: str | None = None


@router.post("", response_model=ChatOut)
async def create_chat(body: ChatCreateIn | None = None, user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    title = _title_from_prompt(body.title) if body and body.title else "New chat"
    chat = Chat(user_id=user.id, title=title)
    db.add(chat)
    await db.commit()
    return ChatOut(id=chat.id, title=chat.title, is_summarized=chat.is_summarized)


@router.get("", response_model=list[ChatOut])
async def list_chats(limit: int = 30, offset: int = 0, user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Chat).where(Chat.user_id == user.id, Chat.is_deleted == False)
        .order_by(Chat.created_at.desc()).limit(limit).offset(offset)
    )
    return [ChatOut(id=c.id, title=c.title, is_summarized=c.is_summarized) for c in result.scalars().all()]


class ChatRenameIn(BaseModel):
    title: str


@router.patch("/{chat_id}", response_model=ChatOut)
async def rename_chat(chat_id: str, body: ChatRenameIn, user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    chat = await db.get(Chat, chat_id)
    if not chat or chat.user_id != user.id or chat.is_deleted:
        raise HTTPException(404, "chat not found")
    title = body.title.strip()
    if not title:
        raise HTTPException(422, "title cannot be empty")
    chat.title = title[:256]
    await db.commit()
    return ChatOut(id=chat.id, title=chat.title, is_summarized=chat.is_summarized)


@router.get("/{chat_id}")
async def get_chat(chat_id: str, user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    chat = await _own_chat(db, chat_id, user)
    if chat.is_deleted:
        raise HTTPException(404, "chat not found")
    return ChatOut(id=chat.id, title=chat.title, is_summarized=chat.is_summarized)


@router.delete("/{chat_id}")
async def delete_chat(chat_id: str, user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    chat = await db.get(Chat, chat_id)
    if not chat or chat.user_id != user.id:
        raise HTTPException(404, "chat not found")
    chat.is_deleted = True
    await db.commit()
    return {"ok": True}


async def _hard_delete_chat(db: AsyncSession, chat_id: str) -> None:
    run_ids_subq = select(Run.id).where(Run.chat_id == chat_id).scalar_subquery()
    task_ids_subq = select(TaskRecord.id).where(TaskRecord.run_id.in_(run_ids_subq)).scalar_subquery()

    await db.execute(sa_delete(ValidationAttempt).where(ValidationAttempt.task_id.in_(task_ids_subq)))
    await db.execute(sa_delete(ToolCall).where(ToolCall.task_id.in_(task_ids_subq)))
    await db.execute(sa_delete(TaskRecord).where(TaskRecord.run_id.in_(run_ids_subq)))
    await db.execute(sa_delete(PlanVersion).where(PlanVersion.run_id.in_(run_ids_subq)))
    await db.execute(sa_delete(ScheduledJob).where(ScheduledJob.chat_id == chat_id))
    await db.execute(sa_delete(Run).where(Run.chat_id == chat_id))
    chat = await db.get(Chat, chat_id)
    if chat:
        await db.delete(chat)
    await db.commit()


@router.get("/{chat_id}/messages")
async def get_messages(chat_id: str, user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await _own_chat(db, chat_id, user)
    result = await db.execute(select(Run).where(Run.chat_id == chat_id).order_by(Run.created_at))
    messages = []
    for r in result.scalars().all():
        messages.append({"id": f"{r.id}-user", "role": "user", "content": r.prompt, "created_at": r.created_at.isoformat()})
        if r.final_answer:
            messages.append({
                "id": f"{r.id}-assistant", "role": "assistant", "content": r.final_answer,
                "created_at": (r.completed_at or r.created_at).isoformat(),
            })
    return messages



@router.post("/{chat_id}/messages")
async def send_message(chat_id: str, body: SendMessageIn, user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    chat = await db.get(Chat, chat_id)
    if not chat or chat.user_id != user.id or chat.is_deleted:
        raise HTTPException(404, "chat not found")

    chat_history_text = await assemble_chat_history(db, chat)
    if estimate_tokens(chat_history_text) > context_budget():
        raise HTTPException(409, "context limit reached for this chat — summarize or drop older context before sending another message")

    run = Run(chat_id=chat_id, prompt=body.content, trigger=RunTrigger.user)
    db.add(run)
    if chat.title == "New chat":
        chat.title = _title_from_prompt(body.content)
    await db.commit()

    spawn_run(run.id, user.id, chat_id)
    return {"run_id": run.id}


@router.post("/{chat_id}/runs/{run_id}/cancel")
async def cancel(chat_id: str, run_id: str, user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    chat = await db.get(Chat, chat_id)
    if not chat or chat.user_id != user.id:
        raise HTTPException(404, "chat not found")
    run = await db.get(Run, run_id)
    if not run or run.chat_id != chat_id:
        raise HTTPException(404, "run not found")
    cancel_run(run_id)
    return {"ok": True}


@router.post("/{chat_id}/respond")
async def respond(chat_id: str, body: RespondByChatIn, user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await _own_chat(db, chat_id, user)
    stmt = (
        select(TaskRecord).join(Run, TaskRecord.run_id == Run.id)
        .where(Run.chat_id == chat_id, TaskRecord.task_index == body.task_id, TaskRecord.status == TaskStatus.awaiting_input)
    )
    if body.run_id:
        stmt = stmt.where(TaskRecord.run_id == body.run_id)
    result = await db.execute(stmt.order_by(TaskRecord.created_at.desc()))
    task = result.scalars().first()
    if not task:
        raise HTTPException(409, "no task in this chat is currently awaiting input at that index")
    payload = {"answer": body.answer, "approved": body.approved}
    if not resolve_wait(task.id, payload):
        raise HTTPException(409, "no pending wait for this task (it may have already timed out)")
    return {"ok": True}


@router.get("/{chat_id}/context-usage")
async def context_usage(chat_id: str, user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    chat = await _own_chat(db, chat_id, user)

    chat_history_text = await assemble_chat_history(db, chat)
    used_tokens = estimate_tokens(chat_history_text)
    budget_tokens = context_budget()
    limit_tokens = max(budget_tokens, used_tokens)

    return {
        "used_tokens": used_tokens, "limit_tokens": limit_tokens, "budget_tokens": budget_tokens,
        "reserved_tokens": settings.context_reserved_tokens, "context_window_tokens": settings.context_token_limit,
        "used_chars": used_tokens * 4, "limit_chars": limit_tokens * 4,
        "is_summarized": chat.is_summarized,
        "over_limit": used_tokens > budget_tokens, "has_dropped_older_context": chat.context_cutoff_at is not None,
    }


@router.get("/{chat_id}/context-text")
async def context_text(chat_id: str, user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """The chat history exactly as SOMA carries it into its next run (after any summary or drop), for copying."""
    chat = await db.get(Chat, chat_id)
    if not chat or chat.user_id != user.id:
        raise HTTPException(404, "chat not found")
    return {"text": await assemble_chat_history(db, chat)}


@router.get("/{chat_id}/context-breakdown")
async def context_breakdown_endpoint(chat_id: str, user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    chat = await _own_chat(db, chat_id, user)

    return await context_breakdown(db, chat)


@router.post("/{chat_id}/drop-older-context")
async def drop_older_context_endpoint(chat_id: str, user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    chat = await db.get(Chat, chat_id)
    if not chat or chat.user_id != user.id:
        raise HTTPException(404, "chat not found")
    await drop_older_context(db, chat)
    return {"ok": True, "context_cutoff_at": chat.context_cutoff_at.isoformat()}


@router.post("/{chat_id}/summarize")
async def summarize_chat(chat_id: str, user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    chat = await db.get(Chat, chat_id)
    if not chat or chat.user_id != user.id:
        raise HTTPException(404, "chat not found")
    return {"ok": True, **await summarize_chat_history(db, chat)}


@router.get("/{chat_id}/stream")
async def stream_chat(chat_id: str, token: str = ""):
    # EventSource can't send headers, so the token arrives in the query. The session is opened by hand
    # so it is released before the stream starts instead of being held for as long as the tab is open.
    async with database.SessionLocal() as db:
        await _own_chat(db, chat_id, await get_current_user(token or None, db))
    return StreamingResponse(
        sse.stream(chat_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

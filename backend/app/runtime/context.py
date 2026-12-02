"""Builds the context sent to the Planner and Executor, and measures how full a chat is."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.token_budget import estimate_tokens as estimate_prompt_tokens
from app.config import get_settings
from app.memory.library import MdLibrary
from app.memory.memories import load_all_memories
from app.models import Chat, Run, RunStatus
from app.tools.registry import REGISTRY


@dataclass
class AssembledContext:
    chat_history_text: str
    memories_text: str
    matched_skills: list[str]
    matched_retrospects: list[str]
    selected_tools: list[str]
    active_browser_session: str = "(none)"
    whitelist_text: str = "(none whitelisted yet)"
    prompt_tokens_estimate: int = 0


def estimate_tokens(text: str) -> int:
    return len(text) // 4


def context_budget() -> int:
    settings = get_settings()
    return max(settings.context_token_limit - settings.context_reserved_tokens, 1)


ACTIVE_RUN_STATUSES = (RunStatus.planning, RunStatus.running, RunStatus.awaiting_input)
ANSWER_PREVIEW_CHARS = 160
COMPACTED_NOTE = (
    "(Older runs above are compacted: prompt, status and a short answer preview only. "
    "Call list_runs for every run in this chat, or get_task_info with a run id for a run's full answer and tasks.)"
)


def _run_summary_line(run: "Run") -> str:
    return f"- run {run.id}\n  prompt: {run.prompt}\n  status: {run.status.value}\n  final_answer: {run.final_answer or '(n/a)'}"


def _compacted_run_line(run: "Run") -> str:
    answer = " ".join((run.final_answer or "").split())
    preview = answer if len(answer) <= ANSWER_PREVIEW_CHARS else answer[:ANSWER_PREVIEW_CHARS] + "..."
    return f"- run {run.id}\n  prompt: {run.prompt}\n  status: {run.status.value}\n  answer: {preview or '(none)'}"


async def assemble_chat_history(db: AsyncSession, chat: Chat) -> str:
    if chat.is_summarized:
        stmt = select(Run).where(Run.chat_id == chat.id)
        if chat.summarized_at:
            stmt = stmt.where(Run.created_at > chat.summarized_at)
        stmt = stmt.order_by(Run.created_at)
        newer_runs = (await db.execute(stmt)).scalars().all()
        summary = f"{chat.running_summary}\n{COMPACTED_NOTE}"
        if not newer_runs:
            return summary
        newer_block = "\n".join(_run_summary_line(r) for r in newer_runs)
        return f"{summary}\n\n(since summarizing)\n{newer_block}"
    stmt = select(Run).where(Run.chat_id == chat.id).order_by(Run.created_at)
    if chat.context_cutoff_at:
        stmt = stmt.where(Run.created_at >= chat.context_cutoff_at)
    result = await db.execute(stmt)
    runs = result.scalars().all()
    if not runs:
        return "(no prior prompts in this chat)" if not chat.context_cutoff_at else "(older prompts dropped from context — still visible in History)"
    return "\n".join(_run_summary_line(r) for r in runs)


async def summarize_chat_history(db: AsyncSession, chat: Chat) -> dict:
    """Compacts every finished run in the chat to a short entry, but only if that makes the history smaller.
    Can be run again as the chat grows.

    Runs still working are left out of the summary and keep showing live under "since summarizing",
    so their status and answer are never frozen in a stale state."""
    stmt = select(Run).where(Run.chat_id == chat.id).order_by(Run.created_at)
    if chat.context_cutoff_at:
        stmt = stmt.where(Run.created_at >= chat.context_cutoff_at)
    runs = (await db.execute(stmt)).scalars().all()
    active = [r for r in runs if r.status in ACTIVE_RUN_STATUSES]
    cutoff = min(r.created_at for r in active) - timedelta(microseconds=1) if active else datetime.now(timezone.utc)
    covered = [r for r in runs if r.created_at <= cutoff]

    before = estimate_tokens(await assemble_chat_history(db, chat))
    unchanged = {"runs_summarized": 0, "used_tokens_before": before, "used_tokens_after": before}
    if not covered:
        return {**unchanged, "reason": "nothing_to_summarize"}
    chat.running_summary = "\n".join(_compacted_run_line(r) for r in covered)
    chat.is_summarized = True
    chat.summarized_at = cutoff
    after = estimate_tokens(await assemble_chat_history(db, chat))
    if after >= before:  # run ids and the note cost more than short chats save: leave the history as it is
        await db.rollback()
        await db.refresh(chat)
        return {**unchanged, "reason": "already_compact"}
    await db.commit()
    return {"runs_summarized": len(covered), "used_tokens_before": before, "used_tokens_after": after}


async def drop_older_context(db: AsyncSession, chat: Chat) -> None:
    """Stops feeding everything before now into the context. That includes an earlier summary."""
    chat.context_cutoff_at = datetime.now(timezone.utc)
    chat.is_summarized = False
    chat.running_summary = ""
    chat.summarized_at = None
    await db.commit()


async def assemble_memories(db: AsyncSession, memories_dir: str, user_id: str) -> str:
    from app.models import Memory

    # Other users' files are left out; hand-written files that no account owns are still read.
    others = (await db.execute(select(Memory.file_path).where(Memory.user_id != user_id))).scalars().all()
    text = load_all_memories(memories_dir, exclude=frozenset(others))
    return text or "(no memories saved)"


def search_skills(skills_dir: str, prompt: str, top_k: int = 3) -> list[str]:
    lib = MdLibrary(skills_dir)
    docs = lib.search(prompt, top_k=top_k)
    return [f"## Skill: {d.title}\n{d.body}" for d in docs]


def search_retrospects(retrospects_dir: str, prompt: str, top_k: int = 3) -> list[str]:
    lib = MdLibrary(retrospects_dir)
    docs = lib.search(prompt, top_k=top_k, recency_bias=True)
    return [f"## Retrospect: {d.title}\n{d.body}" for d in docs]


def select_tools() -> list[str]:
    return sorted(REGISTRY.keys())


async def list_whitelist_for_context(db: AsyncSession, user_id: str) -> str:
    from app.models import WhitelistEntry

    result = await db.execute(select(WhitelistEntry).where(WhitelistEntry.user_id == user_id))
    entries = result.scalars().all()
    if not entries:
        return "(none whitelisted yet — propose_whitelist_change if the user's request needs a specific site)"

    lines = []
    for e in entries:
        label = f"{e.name} ({e.pattern})" if e.name else e.pattern
        if e.note:
            label += f" — {e.note}"
        lines.append(f"- {label}")
    return (
        "browser_open can go to any page on these sites; an entry that includes a path is that site's START page — "
        "open it exactly as written when no specific URL is given:\n" + "\n".join(lines)
    )


async def assemble_context(db: AsyncSession, chat: Chat, prompt: str) -> AssembledContext:
    settings = get_settings()
    chat_history = await assemble_chat_history(db, chat)
    memories_text = await assemble_memories(db, settings.memories_dir, chat.user_id)
    skills = search_skills(settings.skills_dir, prompt)
    retrospects = search_retrospects(settings.retrospects_dir, prompt)
    tools = select_tools()
    return AssembledContext(
        chat_history_text=chat_history,
        memories_text=memories_text,
        matched_skills=skills,
        matched_retrospects=retrospects,
        selected_tools=tools,
        active_browser_session=_active_browser_session_note(chat.id),
        whitelist_text=await list_whitelist_for_context(db, chat.user_id),
    )


async def context_breakdown(db: AsyncSession, chat: Chat, prompt: str = "") -> dict:
    settings = get_settings()
    from app.tools.registry import tools_listing_for_prompt

    memories_text = await assemble_memories(db, settings.memories_dir, chat.user_id)
    skills = search_skills(settings.skills_dir, prompt)
    retrospects = search_retrospects(settings.retrospects_dir, prompt)
    whitelist_text = await list_whitelist_for_context(db, chat.user_id)
    chat_history_text = await assemble_chat_history(db, chat)

    categories = {
        "system_instructions": estimate_tokens(SOMA_CAPABILITIES_NOTE),
        "tool_definitions": estimate_tokens(tools_listing_for_prompt()),
        "memories": estimate_tokens(memories_text),
        "skills_and_retrospects": estimate_tokens("\n\n".join(skills + retrospects)),
        "whitelist": estimate_tokens(whitelist_text),
        "chat_history": estimate_tokens(chat_history_text),
    }
    placeholder_only = {
        "memories": not bool(memories_text.strip()) or memories_text == "(no memories saved)",
        "whitelist": whitelist_text.startswith("(none whitelisted yet"),
    }
    from app.agents.llm_config import resolve_llm_config

    reserved_for_response = (await resolve_llm_config(db, chat.user_id)).max_tokens
    used_total = sum(categories.values())
    window = settings.context_token_limit
    return {
        "context_window_tokens": window,
        "reserved_for_response_tokens": reserved_for_response,
        "used_total_tokens": used_total,
        "remaining_tokens": max(window - used_total - reserved_for_response, 0),
        "categories": categories,
        "placeholder_only": placeholder_only,
        "chat_history_budget_tokens": context_budget(),
        "is_summarized": chat.is_summarized,
    }


def _active_browser_session_note(chat_id: str) -> str:
    from app.tools.browser import active_session_info

    info = active_session_info(chat_id)
    if not info:
        return "(none — browser_open a URL to start one)"
    return f"Open on {info['url']} (last used {info['idle_seconds']}s ago) — call browser_read or browser_act directly, no need to browser_open again unless you want a different page."


SOMA_CAPABILITIES_NOTE = """## What you are, and how your own capabilities work
You are SOMA, executing this task autonomously. A few things about your \
own architecture that affect how you should behave:
- **Tools** are a small, fixed set (listed below) — the only things you \
can actually do. You can never invent a tool that isn't listed.
- **Other runs.** The user can send several prompts at once, so other runs \
in this chat may be working in parallel or already finished. `list_runs` \
shows every run in this chat with its status, progress and a short answer \
preview; `get_task_info` with a run id returns that run's full answer and \
every task's result. Older runs may appear in the chat history only as \
short summaries — the same two tools recover their detail.
- **Skills** are reusable procedures learned from past successes — if \
one is shown below (matched to this task), it's a known-good way to \
approach something similar; follow it rather than reinventing the \
approach from scratch.
- **Retrospects** are lessons from past failures — if one is shown \
below, it describes a mistake to specifically avoid repeating.
- **The whitelist** (below) is the ONLY sites you're allowed to open \
in a browser. If the task/prompt already gives you a specific URL, \
navigate to THAT EXACT URL once you've confirmed it's covered by an \
entry below (host match, and path/scheme/port if the entry specifies \
them) — never substitute the whitelist entry's own stored pattern as \
the destination instead of the URL you were actually given. Only when \
the request is vague (no specific URL given, e.g. "open the dashboard") \
does "check the whitelist" mean picking a matching entry's own \
site/URL to use. Before asking the user which site to use, or trying a \
URL that isn't listed, CHECK THIS LIST FIRST — if the request \
reasonably matches an entry already there (by name or by what it's \
for), use it without asking. Only ask the user if there are multiple \
plausible matches and it's genuinely ambiguous which one they mean. \
Only propose a NEW whitelist entry (via propose_whitelist_change) if \
the site genuinely isn't there at all — never ask the user to approve \
a URL manually; propose it as a real whitelist change instead. When \
proposing one, use the URL to start from (path included): the whole \
site becomes reachable and that URL is where you start."""


async def fit_planner_context(db: AsyncSession, chat: Chat, ctx: AssembledContext, prompt: str, room_tokens: int) -> str:
    """The Planner's context, with the chat's prior runs compacted (and the oldest left out) when the whole
    doesn't fit `room_tokens`. Only this prompt changes, not the stored chat; list_runs still shows every run."""
    rendered = render_context_for_planner(ctx, prompt)
    if estimate_prompt_tokens(rendered) <= room_tokens:
        return rendered
    stmt = select(Run).where(Run.chat_id == chat.id).order_by(Run.created_at)
    if chat.context_cutoff_at:
        stmt = stmt.where(Run.created_at >= chat.context_cutoff_at)
    lines = [_compacted_run_line(r) for r in (await db.execute(stmt)).scalars().all()]

    def render_leaving_out(n: int) -> str:
        note = f"\n(The {n} oldest runs are left out here to fit the context window; list_runs shows every run.)" if n else ""
        ctx.chat_history_text = "\n".join(lines[n:]) + f"\n{COMPACTED_NOTE}{note}"
        return render_context_for_planner(ctx, prompt)

    lo, hi = 0, len(lines)  # fewer left out = longer, so find the fewest that fit
    while lo < hi:
        mid = (lo + hi) // 2
        if estimate_prompt_tokens(render_leaving_out(mid)) <= room_tokens:
            hi = mid
        else:
            lo = mid + 1
    return render_leaving_out(lo)


def render_context_for_planner(ctx: AssembledContext, prompt: str) -> str:
    parts = [
        SOMA_CAPABILITIES_NOTE,
        f"## Current date and time (UTC)\n{datetime.now(timezone.utc).isoformat()}",
        f"## Prior prompts in this chat\n{ctx.chat_history_text}",
        f"## User's standing notes (Memories)\n{ctx.memories_text}",
        f"## Active browser session for this chat\n{ctx.active_browser_session}",
        f"## Whitelisted sites (check here before asking which site to use)\n{ctx.whitelist_text}",
    ]
    if ctx.matched_skills:
        parts.append("\n\n".join(ctx.matched_skills))
    if ctx.matched_retrospects:
        parts.append("\n\n".join(ctx.matched_retrospects))
    parts.append(f"## Available tools\n{', '.join(ctx.selected_tools)}")
    parts.append(f"## Current prompt\n{prompt}")
    return "\n\n".join(parts)

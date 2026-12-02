"""The FastAPI app: routes, CORS, and the background loops started at boot."""
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.database import init_db
from app.routers import auth, chats, history, mcp, memories, metrics, retrospects, scheduled_jobs, settings, skills, tools, whitelist
from app.scheduler.cron_runner import cron_loop
from app.tools.browser import shutdown as shutdown_browser, sweep_idle_sessions
from app.tools.mcp_client import mcp_manager


async def _idle_browser_session_sweep_loop() -> None:
    while True:
        await asyncio.sleep(300)
        try:
            await sweep_idle_sessions()
        except Exception as e:
            print(f"[idle_browser_session_sweep] error: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    await mcp_manager.start_all()
    cron_task = asyncio.create_task(cron_loop())
    sweep_task = asyncio.create_task(_idle_browser_session_sweep_loop())
    yield
    cron_task.cancel()
    sweep_task.cancel()
    await mcp_manager.stop_all()
    await shutdown_browser()


app = FastAPI(title="SOMA", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(chats.router)
app.include_router(memories.router)
app.include_router(scheduled_jobs.router)
app.include_router(skills.router)
app.include_router(retrospects.router)
app.include_router(whitelist.router)
app.include_router(tools.router)
app.include_router(mcp.router)
app.include_router(settings.router)
app.include_router(history.router)
app.include_router(metrics.router)


@app.get("/api/health")
async def health():
    return {"status": "ok"}

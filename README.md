# SOMA

SOMA is a local-first AI agent. You describe what you want in a chat; SOMA plans the work as a set of tasks, does them with a fixed set of tools (files, a real browser, and any MCP servers you connect), checks its own results, repairs or re-plans when something fails, and remembers what it learned for next time.

It runs on your machine: a FastAPI backend with PostgreSQL, a React frontend, and any OpenAI-compatible model endpoint (a local server such as Ollama, or Azure OpenAI). There is no agent framework underneath: the scheduler is plain asyncio.

## How a request is handled

1. **Plan.** The Planner reads your prompt, the chat so far, your memories, matching skills and lessons, and the whitelist. Small talk gets a direct reply. Anything else becomes a graph of tasks with dependencies and success criteria.
2. **Execute.** Independent tasks run in parallel. For each task the Executor calls tools until it is done, or asks you a question when it genuinely needs one.
3. **Validate.** The Validator checks each result against the task's success criteria.
4. **Repair.** A failed task is retried with the Validator's feedback, then repaired (new guidance, or split into smaller tasks), then the remaining work is re-planned. A run that ends with failed tasks leaves behind one short lesson for future plans.
5. **Answer.** SOMA writes a summary of what was accomplished, streamed as it is written. A fully successful run is saved as a reusable skill once it finishes (one skill per run, not per task).

Every prompt starts its own run. You can send more prompts while earlier ones are still working: they run side by side, each can be cancelled independently, and SOMA can look up the state of the other runs in the same chat (`list_runs`). Progress streams to the browser live: the current step, timers, tool calls, retries and the answer as it is written.

## The interface

| Page | What it is for |
|---|---|
| chat | Talk to SOMA, watch runs work, answer its questions, cancel runs. The context bar shows how full the chat is and can summarize it (only when that saves space) or drop older context. `Ctrl K` jumps anywhere. |
| history | Every past run with its tasks, tool calls and results. |
| memories | Standing notes SOMA reads on every run. |
| skills | Reusable procedures SOMA learned or you wrote. Edit them, or have SOMA improve one. |
| retrospects | Lessons from tasks that failed. |
| scheduled jobs | One-time or recurring runs, each with its own chat. |
| whitelist | The sites SOMA's browser may go to. |
| mcp servers | Connect MCP servers, see their status and tools, and choose which tools SOMA can use. |
| tools | Everything SOMA can call, with parameters. |
| metrics | Tokens, estimated cost, success rates, tool usage. |
| settings | Model, retry and cost settings, saved separately per provider. |

Light and dark themes are supported.

## Tools

- **Files** (inside your own workspace folder only): `list_dir`, `read_file`, `search_text`, `find_files`, `count`, `file_info`, `diff_files`, `get_current_time`, `make_dir`, `write_file`, `move_file`, `copy_file`, `delete_file` (one file at a time), `create_archive`, `extract_archive`.
- **Browser** (Playwright/Chromium): `browser_open`, `browser_read`, `browser_act`, `browser_close`. Reads are compact and show only what changed since the last look. Actions cover click, double click, right click, hover, type, key presses, check, select, scroll and drag.
- **Runs**: `get_task_info` and `list_runs` let SOMA inspect earlier tasks and the other runs in its chat.
- **Whitelist**: `propose_whitelist_change` asks you to approve adding, changing or removing an entry.
- **MCP servers** you connect appear as `<server>__<tool>` (see below).

Scheduling is done on the scheduled jobs page, not from a chat prompt.

### The whitelist

SOMA's browser can only go to what you whitelist. Browser entries can be a bare domain (`example.com`) or a full URL. Either way the whole site is allowed (same scheme, host and subdomains, and port if you gave one). A full URL also marks the **start page**: whitelisting `https://app.example.com/portal/home` lets SOMA browse anywhere on `https://app.example.com`, and it opens exactly that URL when you say "open the portal".

Every navigation in the browser is checked, not only the first: link clicks, form submits, scripts, and each step of a redirect. Anything outside the whitelist is stopped before it leaves the browser and SOMA is told what was blocked. Popups and new tabs are disabled. Resources a whitelisted page loads by itself (scripts, images, embedded frames) load normally.

SOMA can propose whitelist changes, and every proposal needs your approval in the chat.

## Requirements

- Python 3.10 or newer
- Node.js 18 or newer
- Docker (for PostgreSQL), or an existing PostgreSQL 14+ server
- An OpenAI-compatible model endpoint: a local server such as Ollama (`http://localhost:11434/v1`), or Azure OpenAI

## Setup

### 1. Database

```
docker run -d --name soma-pg -e POSTGRES_USER=soma -e POSTGRES_PASSWORD=soma -e POSTGRES_DB=soma -p 5432:5432 postgres:16
```

Tables are created automatically on first start. There are no migrations: the schema in `backend/app/models.py` is always the final one. If you update SOMA and the schema changed, the backend stops at startup and tells you so; rebuild the database from the current models with:

```
cd backend
python -m app.reset_db        # asks for confirmation; add --yes to skip the prompt
```

This deletes everything in that database. Your skills, retrospects, memories and workspace files under `backend/data/` are not touched.

### 2. Backend

```
cd backend
pip install -r requirements.txt
playwright install chromium
cp .env.example .env          # then edit it (see Configuration)
uvicorn app.main:app --reload
```

The API listens on http://localhost:8000.

### 3. Frontend

```
cd frontend
npm install
npm run dev
```

Open http://localhost:5173, register an account, and start chatting.

### Trying SOMA without a model

To see the interface working with no model endpoint, start the scripted stand-in on port 8001 (the default `SOMA_LLM_BASE_URL`) before sending a prompt:

```
cd backend
uvicorn dev.fake_llm:app --port 8001
```

## Configuration

Settings are environment variables prefixed `SOMA_`, read from `backend/.env`. The full list with defaults is in `backend/app/config.py`.

| Variable | Meaning |
|---|---|
| `SOMA_DATABASE_URL` | PostgreSQL URL, e.g. `postgresql+asyncpg://soma:soma@localhost:5432/soma` |
| `SOMA_LLM_BACKEND` | `local` (any OpenAI-compatible server, e.g. Ollama) or `azure_openai` |
| `SOMA_LLM_BASE_URL` | Model endpoint, e.g. `http://localhost:11434/v1` for Ollama. For Azure, the resource root, e.g. `https://<resource>.openai.azure.com` |
| `SOMA_LLM_API_KEY` | API key, if the endpoint needs one |
| `SOMA_LLM_MODEL` | Model or deployment name sent with each request |
| `SOMA_AUTH_SECRET_KEY` | Signs login tokens. If unset, SOMA generates one and stores it in `backend/data/auth_secret` |
| `SOMA_CORS_ORIGINS` | JSON list of browser origins allowed to call the API (default: the Vite dev server) |
| `SOMA_MCP_CONFIG_PATH` | MCP servers file (default `./data/mcp_servers.json`) |
| `SOMA_CONTEXT_TOKEN_LIMIT` | The model's context window in tokens (default 256000) |
| `SOMA_MAX_CONCURRENT_TASKS_PER_RUN` | Parallel tasks within one run (default 4) |
| `SOMA_REPAIR_TIER1_RETRIES`, `SOMA_REPAIR_TIER2_RETRIES`, `SOMA_MAX_REPLANS_PER_RUN` | How hard SOMA tries before giving up on a task |

Azure endpoints use the unified `v1` API (`{base_url}/openai/v1/chat/completions`), so no API version is needed. Most of these can also be changed per user on the settings page, and are stored separately for a local model and for Azure so switching between them never overwrites the other's values. The settings page can also convert estimated cost to INR using a rate you set.

### Adding MCP servers (optional; none are included)

Open the **mcp servers** page: add a server by giving its command, arguments and environment, press **test connection** to see the tools it offers, then **add server**. Each server shows its status (connected, failed, disabled, stopped) and every tool it offers, and you can switch individual tools off so SOMA doesn't see them. Only the administrator can change servers (the first account created), because a server is a program that runs on the machine; everyone can see them.

The page keeps its list in `backend/data/mcp_servers.json`, which you can also write by hand (an example is in `backend/mcp_servers.example.json`):

```json
{"mcpServers": {"notes": {
  "command": "node",
  "args": ["/path/to/server.js"],
  "env": {"API_TOKEN": "..."},
  "tools": ["search", "read"],
  "timeout": 120
}}}
```

Each enabled server is started as a local process when the backend starts, and its tools appear on the tools page under `mcp:<name>`. Saved environment values (tokens) are never shown again in the interface. `tools` limits which of the server's tools are exposed (every exposed tool is listed in every prompt, so fewer tools means smaller prompts); `enabled: false` switches a server off; `timeout` and `startup_timeout` are in seconds. A server that fails to start is skipped and logged, and the rest carry on. Only stdio servers are supported. MCP tools are not covered by the whitelist.

## Skills, retrospects and memories

Plain markdown files under `backend/data/` (`skills/`, `retrospects/`, `memories/`), found again by keyword search (BM25), with no embeddings or vector database. When a run finishes, it creates or refines one skill if it succeeded, or writes one retrospect if some of its tasks failed; nothing is written while tasks are still running. You can also draft skills yourself and edit any of them from the interface.

## Known limitations

- Context limits use an estimate of characters per token, not the model's real tokenizer.
- Final-answer streaming needs a backend that supports `stream: true`; otherwise SOMA falls back to a single response.
- If several tasks in one chat are waiting for your input at the same moment, answers are matched to the run you answer in; without a run id SOMA picks the most recent match.
- A drag-and-drop target is sometimes only reachable by CSS selector, because pages rarely mark drop zones.
- Login rate limiting is kept in the backend process's memory, so it assumes a single backend worker.

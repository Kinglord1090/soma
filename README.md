# SOMA 🧠

SOMA is a local-first AI agent that you give work to in a chat. It plans the request as a set of tasks, does them with files, a real browser and any MCP servers you connect, checks its own results, repairs or re-plans when something fails, and remembers what it learned. It runs on your machine with a FastAPI backend, PostgreSQL, a React frontend and any OpenAI-compatible model endpoint.

## Features

- **Task Planning**: Turns a prompt into tasks with dependencies and success criteria, and runs independent tasks in parallel. Small talk gets a direct reply.
- **Self-Checking and Repair**: Validates every result, retries with feedback, splits tasks that fail and re-plans the remaining work.
- **File Tools**: Reads, writes, searches and archives files inside your own workspace folder only.
- **Whitelisted Browser**: Uses Playwright/Chromium and visits only the sites you allow. Changes it proposes to the whitelist need your approval.
- **MCP Servers**: Connect your own stdio MCP servers and choose which of their tools SOMA can use. None are included.
- **Learning Over Time**: Saves successful runs as skills, keeps short lessons from failures and reads your memories, all as plain markdown files.
- **Scheduled Jobs**: Runs prompts once or on a recurring schedule.
- **Live Web Interface**: Streams progress and answers, shows history and metrics, and supports light and dark themes. `Ctrl K` jumps anywhere.
- **No Agent Framework**: The scheduler is plain `asyncio`.

## Installation

You need Python 3.10 or newer, Node.js 18 or newer, PostgreSQL 14 or newer (or Docker) and an OpenAI-compatible model endpoint such as Ollama or Azure OpenAI.

1. Clone the repository:
    ```bash
    git clone https://github.com/Kinglord1090/soma.git
    cd soma
    ```
2. Start the database:
    ```bash
    docker run -d --name soma-pg -e POSTGRES_USER=soma -e POSTGRES_PASSWORD=soma -e POSTGRES_DB=soma -p 5432:5432 postgres:16
    ```
3. Install the backend dependencies:
    ```bash
    cd backend
    pip install -r requirements.txt
    playwright install chromium
    ```
4. Configure environment variables:
    ```bash
    cp .env.example .env
    # Set your database URL and model endpoint in the .env file
    ```
5. Install the frontend dependencies:
    ```bash
    cd ../frontend
    npm install
    ```

## Configuration

Settings are environment variables prefixed `SOMA_`, read from `backend/.env`. The full list with defaults is in `backend/app/config.py`.

- **`SOMA_DATABASE_URL`**: PostgreSQL URL.
- **`SOMA_LLM_BACKEND`**: `local` for any OpenAI-compatible server, or `azure_openai`.
- **`SOMA_LLM_BASE_URL`**: Model endpoint, e.g. `http://localhost:11434/v1` for Ollama, or the resource root for Azure.
- **`SOMA_LLM_API_KEY`** and **`SOMA_LLM_MODEL`**: API key (if needed) and model or deployment name.
- **`SOMA_AUTH_SECRET_KEY`**: Signs login tokens. If left unset, SOMA generates one.
- **`SOMA_CONTEXT_TOKEN_LIMIT`**: The model's context window in tokens.

Most model, retry and cost settings can also be changed on the settings page. MCP servers are added on the mcp servers page by the first account created; see `backend/mcp_servers.example.json` for the file format.

Tables are created on first start and there are no migrations. If the backend reports a schema change, run `python -m app.reset_db` from `backend/`, which deletes everything in the database.

## Usage

1. Start the backend:
    ```bash
    cd backend
    uvicorn app.main:app --reload
    ```
2. In a second terminal, start the frontend:
    ```bash
    cd frontend
    npm run dev
    ```
3. Open `http://localhost:5173`, register an account and start chatting.
4. To try the interface without a model, run the scripted stand-in from `backend/` on the default endpoint:
    ```bash
    uvicorn dev.fake_llm:app --port 8001
    ```

## Project Structure

```
soma/
├── backend/
│   ├── app/              # API, agents, runtime, scheduler, memory and tools
│   ├── data/             # Skills, retrospects, memories and workspaces
│   ├── dev/              # Scripted stand-in model
│   ├── tests/            # Backend tests
│   ├── .env.example      # Environment variable template
│   └── requirements.txt  # Dependencies
├── frontend/             # React interface
├── LICENSE
└── README.md
```

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## Acknowledgments

- Thanks to [FastAPI](https://fastapi.tiangolo.com/), [React](https://react.dev/) and [PostgreSQL](https://www.postgresql.org/) for the foundation.
- Thanks to [Playwright](https://playwright.dev/) for browser automation.
- Built on the [Model Context Protocol](https://modelcontextprotocol.io/) for adding tools.

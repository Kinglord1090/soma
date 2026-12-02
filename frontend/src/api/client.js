const BASE = "/api";
export function getToken() {
  return localStorage.getItem("soma_token");
}
export function setToken(token) {
  if (token) localStorage.setItem("soma_token", token);else localStorage.removeItem("soma_token");
}
export const SESSION_ENDED = "soma:session-ended";

// Turns the API's `{"detail": ...}` error body (string, or a list of validation errors) into readable text.
function readableError(body) {
  try {
    const { detail } = JSON.parse(body);
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map(d => d.msg).join("; ");
  } catch {}
  return body;
}
async function req(path, options = {}) {
  const token = getToken();
  const headers = {
    "Content-Type": "application/json",
    ...(options.headers || {})
  };
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(`${BASE}${path}`, {
    ...options,
    headers
  });
  // A rejected token means the session is over; a failed sign-in (no token yet) is just an error.
  if (res.status === 401 && token) {
    setToken(null);
    window.dispatchEvent(new Event(SESSION_ENDED));
  }
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(readableError(text) || `${res.status} ${res.statusText}`);
  }
  const ct = res.headers.get("content-type") || "";
  return ct.includes("application/json") ? res.json() : res.text();
}
export const api = {
  auth: {
    register: (username, password) => req("/auth/register", {
      method: "POST",
      body: JSON.stringify({
        username,
        password
      })
    }),
    login: (username, password) => req("/auth/login", {
      method: "POST",
      body: JSON.stringify({
        username,
        password
      })
    }),
    me: () => req("/auth/me")
  },
  chats: {
    list: (limit = 30, offset = 0) => req(`/chats?limit=${limit}&offset=${offset}`),
    create: title => req("/chats", {
      method: "POST",
      body: JSON.stringify({
        title
      })
    }),
    rename: (id, title) => req(`/chats/${id}`, {
      method: "PATCH",
      body: JSON.stringify({
        title
      })
    }),
    get: id => req(`/chats/${id}`),
    delete: id => req(`/chats/${id}`, {
      method: "DELETE"
    }),
    messages: id => req(`/chats/${id}/messages`),
    send: (id, content) => req(`/chats/${id}/messages`, {
      method: "POST",
      body: JSON.stringify({
        content
      })
    }),
    cancelRun: (chatId, runId) => req(`/chats/${chatId}/runs/${runId}/cancel`, {
      method: "POST"
    }),
    respond: (chatId, taskId, kind, {
      approved,
      answer
    } = {}, runId) => req(`/chats/${chatId}/respond`, {
      method: "POST",
      body: JSON.stringify({
        task_id: taskId,
        kind,
        approved,
        answer,
        run_id: runId
      })
    }),
    contextUsage: chatId => req(`/chats/${chatId}/context-usage`),
    contextText: chatId => req(`/chats/${chatId}/context-text`),
    contextBreakdown: chatId => req(`/chats/${chatId}/context-breakdown`),
    summarize: chatId => req(`/chats/${chatId}/summarize`, {
      method: "POST"
    }),
    dropOlderContext: chatId => req(`/chats/${chatId}/drop-older-context`, {
      method: "POST"
    })
  },
  memories: {
    list: () => req("/memories"),
    get: id => req(`/memories/${id}`),
    create: (title, body) => req("/memories", {
      method: "POST",
      body: JSON.stringify({
        title,
        body
      })
    }),
    update: (id, title, body) => req(`/memories/${id}`, {
      method: "PUT",
      body: JSON.stringify({
        title,
        body
      })
    }),
    remove: id => req(`/memories/${id}`, {
      method: "DELETE"
    }),
    usageHint: () => req("/memories/usage-hint")
  },
  scheduledJobs: {
    list: () => req("/scheduled-jobs"),
    create: body => req("/scheduled-jobs", {
      method: "POST",
      body: JSON.stringify(body)
    }),
    toggle: id => req(`/scheduled-jobs/${id}/toggle`, {
      method: "POST"
    }),
    remove: id => req(`/scheduled-jobs/${id}`, {
      method: "DELETE"
    })
  },
  history: {
    runs: (chatId, limit = 30, offset = 0) => req(`/history/runs?limit=${limit}&offset=${offset}${chatId ? `&chat_id=${chatId}` : ""}`),
    run: id => req(`/history/runs/${id}`),
    search: q => req(`/history/search?q=${encodeURIComponent(q)}`)
  },
  retrospects: {
    list: (limit = 30, offset = 0) => req(`/retrospects?limit=${limit}&offset=${offset}`),
    content: fileNumber => req(`/retrospects/${fileNumber}/content`),
    tags: () => req("/retrospects/tags"),
    update: (fileNumber, payload) => req(`/retrospects/${fileNumber}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
    delete: fileNumber => req(`/retrospects/${fileNumber}`, {
      method: "DELETE"
    })
  },
  skills: {
    list: () => req("/skills"),
    content: id => req(`/skills/${id}/content`),
    draft: prompt => req("/skills/draft", {
      method: "POST",
      body: JSON.stringify({
        prompt
      })
    }),
    approve: id => req(`/skills/${id}/approve`, {
      method: "POST"
    }),
    update: (id, payload) => req(`/skills/${id}`, {
      method: "PUT",
      body: JSON.stringify(payload)
    }),
    improve: id => req(`/skills/${id}/improve`, {
      method: "POST"
    }),
    remove: id => req(`/skills/${id}`, {
      method: "DELETE"
    })
  },
  settings: {
    get: () => req("/settings"),
    update: payload => req("/settings", {
      method: "PATCH",
      body: JSON.stringify(payload)
    })
  },
  metrics: {
    summary: (days = 14) => req(`/metrics/summary?days=${days}`)
  },
  tools: {
    list: () => req("/tools")
  },
  mcp: {
    list: () => req("/mcp"),
    save: payload => req("/mcp", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
    test: payload => req("/mcp/test", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
    update: (name, payload) => req(`/mcp/${name}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
    restart: name => req(`/mcp/${name}/restart`, {
      method: "POST"
    }),
    remove: name => req(`/mcp/${name}`, {
      method: "DELETE"
    })
  },
  whitelist: {
    list: () => req("/whitelist"),
    add: (pattern, note, name) => req("/whitelist", {
      method: "POST",
      body: JSON.stringify({
        pattern,
        note,
        name
      })
    }),
    update: (id, payload) => req(`/whitelist/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
    remove: id => req(`/whitelist/${id}`, {
      method: "DELETE"
    })
  }
};

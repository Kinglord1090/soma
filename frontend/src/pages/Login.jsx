import { useState } from "react";
import { useAuth } from "../AuthContext.jsx";

// Turns the API's `{"detail": ...}` error body (string, or a list of validation errors) into readable text.
function readableError(message) {
  const body = message.replace(/^\d+\s[^:]*:\s*/, "");
  try {
    const {
      detail
    } = JSON.parse(body);
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map(d => d.msg).join("; ");
  } catch {}
  return body;
}
export default function Login() {
  const {
    login,
    register
  } = useAuth();
  const [mode, setMode] = useState("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async e => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      if (mode === "login") await login(username, password);else await register(username, password);
    } catch (err) {
      setError(readableError(err.message));
    } finally {
      setBusy(false);
    }
  };
  return <div className="h-screen w-screen flex items-center justify-center bg-bg">
      <div className="w-full max-w-sm border border-line rounded-lg bg-bg-panel p-6">
        <div className="text-secondary-bright text-xl font-bold mb-1">SOMA</div>
        <div className="text-text-faint text-xs mb-6">
          {mode === "login" ? "sign in to continue" : "create an account"}
        </div>

        <form onSubmit={submit} className="space-y-3">
          <input autoFocus placeholder="username" value={username} onChange={e => setUsername(e.target.value)} className="w-full bg-bg-raised border border-line rounded-md px-3 py-2 text-sm text-text placeholder:text-text-faint focus:outline-none focus:border-secondary-dim" />
          <input type="password" placeholder="password" value={password} onChange={e => setPassword(e.target.value)} className="w-full bg-bg-raised border border-line rounded-md px-3 py-2 text-sm text-text placeholder:text-text-faint focus:outline-none focus:border-secondary-dim" />
          {mode === "register" && <div className="text-text-faint text-xs">
              username: 3-64 letters, digits, _ . - · password: at least 8 characters
            </div>}
          {error && <div className="text-ink-red text-xs">{error}</div>}
          <button type="submit" disabled={busy || !username || !password} className="w-full py-2.5 rounded-md bg-secondary-dim/40 border border-secondary-dim text-secondary-bright text-sm hover:bg-secondary-dim/60 disabled:opacity-40 transition-colors">
            {mode === "login" ? "sign in" : "create account"}
          </button>
        </form>

        <button onClick={() => setMode(mode === "login" ? "register" : "login")} className="mt-4 text-xs text-text-faint hover:text-text-muted">
          {mode === "login" ? "need an account? register" : "have an account? sign in"}
        </button>
      </div>
    </div>;
}

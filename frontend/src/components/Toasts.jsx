import { createContext, useCallback, useContext, useEffect, useState } from "react";

const ToastContext = createContext({ toast: () => {} });

const KIND_STYLE = {
  info: "border-secondary-dim",
  success: "border-ink-green/70",
  error: "border-ink-red/70",
};

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([]);

  const toast = useCallback((message, kind = "info") => {
    const id = `${Date.now()}-${Math.random()}`;
    setToasts(current => [...current.slice(-3), { id, message, kind }]);
    setTimeout(() => setToasts(current => current.filter(t => t.id !== id)), kind === "error" ? 6000 : 3500);
  }, []);

  // Any action or load that fails without its own handling still tells the user.
  useEffect(() => {
    const onRejection = e => toast(e.reason?.message || String(e.reason), "error");
    window.addEventListener("unhandledrejection", onRejection);
    return () => window.removeEventListener("unhandledrejection", onRejection);
  }, [toast]);

  return <ToastContext.Provider value={{ toast }}>
      {children}
      <div className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 pointer-events-none" aria-live="polite">
        {toasts.map(t => <div key={t.id} className={`animate-fade-up max-w-sm px-3.5 py-2.5 rounded-md border bg-bg-panel text-xs text-text pointer-events-auto ${KIND_STYLE[t.kind]}`}>
            {t.message}
          </div>)}
      </div>
    </ToastContext.Provider>;
}

export const useToast = () => useContext(ToastContext).toast;

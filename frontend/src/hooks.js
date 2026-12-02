import { useEffect, useState } from "react";

// Re-renders the caller once a second while `active`, and returns the current time. Used for live
// "12s" counters; nothing ticks when nothing is running.
export function useTicker(active) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [active]);
  return now;
}

import { createContext, useContext, useMemo, useState } from "react";

// How many runs are working right now. The chat page reports it; the sidebar's SOMA mark reads it.
const ActivityContext = createContext({ activeRuns: 0, setActiveRuns: () => {} });

export function ActivityProvider({ children }) {
  const [activeRuns, setActiveRuns] = useState(0);
  const value = useMemo(() => ({ activeRuns, setActiveRuns }), [activeRuns]);
  return <ActivityContext.Provider value={value}>{children}</ActivityContext.Provider>;
}

export const useActivity = () => useContext(ActivityContext);

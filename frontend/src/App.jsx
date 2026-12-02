import { Suspense, lazy } from "react";
import { Navigate, Routes, Route } from "react-router-dom";
import Sidebar from "./components/Sidebar.jsx";
import CommandPalette from "./components/CommandPalette.jsx";
import { useAuth } from "./AuthContext.jsx";
import Landing from "./pages/Landing.jsx";
import Login from "./pages/Login.jsx";

// Each page is its own chunk, so opening the app only downloads the chat page (metrics pulls in the charts library).
const ChatPage = lazy(() => import("./pages/Chat.jsx"));
const HistoryPage = lazy(() => import("./pages/History.jsx"));
const MemoriesPage = lazy(() => import("./pages/Memories.jsx"));
const ScheduledJobsPage = lazy(() => import("./pages/ScheduledJobs.jsx"));
const MetricsPage = lazy(() => import("./pages/Metrics.jsx"));
const RetrospectsPage = lazy(() => import("./pages/Retrospects.jsx"));
const SkillsPage = lazy(() => import("./pages/Skills.jsx"));
const ToolsPage = lazy(() => import("./pages/Tools.jsx"));
const WhitelistPage = lazy(() => import("./pages/Whitelist.jsx"));
const McpPage = lazy(() => import("./pages/Mcp.jsx"));
const SettingsPage = lazy(() => import("./pages/Settings.jsx"));

function Splash() {
  return <div className="h-full w-full flex items-center justify-center bg-bg">
      <div className="flex items-center gap-2 text-secondary-bright text-3xl font-bold tracking-tight select-none">
        SOMA
        <span className="w-2 h-2 rounded-full bg-secondary animate-soma-pulse" />
      </div>
    </div>;
}

export default function App() {
  const { user, loading } = useAuth();
  if (loading) return <div className="h-screen w-screen"><Splash /></div>;
  if (!user) {
    return <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="*" element={<Landing />} />
      </Routes>;
  }
  return <div className="flex h-screen w-screen overflow-hidden bg-bg">
      <Sidebar />
      <CommandPalette />
      <main className="flex-1 min-w-0 overflow-hidden">
        <Suspense fallback={<Splash />}>
          <Routes>
            <Route path="/" element={<ChatPage />} />
            <Route path="/history" element={<HistoryPage />} />
            <Route path="/memories" element={<MemoriesPage />} />
            <Route path="/scheduled" element={<ScheduledJobsPage />} />
            <Route path="/metrics" element={<MetricsPage />} />
            <Route path="/retrospects" element={<RetrospectsPage />} />
            <Route path="/skills" element={<SkillsPage />} />
            <Route path="/tools" element={<ToolsPage />} />
            <Route path="/whitelist" element={<WhitelistPage />} />
            <Route path="/mcp" element={<McpPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
            <Route path="/settings" element={<SettingsPage />} />
          </Routes>
        </Suspense>
      </main>
    </div>;
}

import { useState } from "react";
import { NavLink } from "react-router-dom";
import { useActivity } from "../ActivityContext.jsx";
import { useAuth } from "../AuthContext.jsx";
import { useTheme } from "../ThemeContext.jsx";
import { NAV } from "../nav.js";
import { OPEN_PALETTE_EVENT } from "./CommandPalette.jsx";
import Icon from "./Icon.jsx";

export const RAIL_HEADER_HEIGHT = "h-16";

const openPalette = () => window.dispatchEvent(new Event(OPEN_PALETTE_EVENT));
const linkClass = isActive => `transition-colors ${isActive ? "bg-secondary/10 text-secondary-bright" : "text-text-muted hover:text-text hover:bg-bg-raised/70"}`;

// The dot next to the SOMA wordmark pulses while any run is working, so the brand itself shows life.
function LivingDot({ className = "" }) {
  const { activeRuns } = useActivity();
  return <span className={`inline-block w-1.5 h-1.5 rounded-full bg-secondary shrink-0 ${activeRuns > 0 ? "animate-soma-pulse" : "opacity-50"} ${className}`} title={activeRuns > 0 ? `${activeRuns} run${activeRuns === 1 ? "" : "s"} working` : "idle"} />;
}

export default function Sidebar() {
  const { user, logout } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const [collapsed, setCollapsed] = useState(() => {
    const stored = localStorage.getItem("soma_nav_collapsed");
    return stored === null ? window.innerWidth < 768 : stored === "1";
  });
  const toggle = () => setCollapsed(c => {
    localStorage.setItem("soma_nav_collapsed", c ? "0" : "1");
    return !c;
  });
  const themeGlyph = theme === "dark" ? "☀" : "☾";

  if (collapsed) {
    return <aside className="w-12 shrink-0 border-r border-line/50 bg-bg-panel flex flex-col items-center">
        <div className={`${RAIL_HEADER_HEIGHT} w-full flex items-center justify-center`}>
          <button onClick={toggle} title="expand" aria-label="expand menu">
            <Icon className="text-text-faint hover:text-text-muted">▸</Icon>
          </button>
        </div>
        <div className="w-full flex flex-col items-center gap-2 pb-4">
          <LivingDot />
          <span className="text-secondary-bright font-bold text-sm select-none" style={{ writingMode: "vertical-rl", textOrientation: "upright", letterSpacing: "0.05em" }}>
            SOMA
          </span>
        </div>
        <nav className="flex-1 flex flex-col gap-1 pt-1">
          {NAV.map(item => <NavLink key={item.to} to={item.to} end={item.to === "/"} title={item.label} aria-label={item.label} className={({ isActive }) => `w-8 h-8 flex items-center justify-center rounded-xl text-sm ${linkClass(isActive)}`}>
              <span aria-hidden="true"><Icon className="text-secondary-bright">{item.icon}</Icon></span>
            </NavLink>)}
        </nav>
        <div className="flex flex-col items-center gap-1 pb-3">
          <button onClick={openPalette} title="quick jump (Ctrl K)" aria-label="quick jump" className="w-8 h-8 rounded-xl text-xs text-text-faint hover:text-text hover:bg-bg-raised/70 transition-colors">⌘</button>
          <button onClick={toggleTheme} title="switch theme" aria-label="switch theme" className="w-8 h-8 rounded-xl text-sm text-text-faint hover:text-text hover:bg-bg-raised/70 transition-colors">{themeGlyph}</button>
        </div>
      </aside>;
  }

  return <aside className="w-56 shrink-0 border-r border-line/50 bg-bg-panel flex flex-col">
      <div className={`${RAIL_HEADER_HEIGHT} px-4 flex items-center justify-between`}>
        <div className="flex items-center gap-2">
          <div className="text-secondary-bright text-2xl font-bold tracking-tight leading-none select-none">SOMA</div>
          <LivingDot className="mt-1" />
        </div>
        <button onClick={toggle} title="collapse" aria-label="collapse menu">
          <Icon className="text-text-faint hover:text-text-muted">◂</Icon>
        </button>
      </div>

      <nav className="flex-1 py-2 px-2.5 space-y-0.5">
        {NAV.map(item => <NavLink key={item.to} to={item.to} end={item.to === "/"} className={({ isActive }) => `flex items-center gap-2.5 px-3 py-2 rounded-xl text-sm ${linkClass(isActive)}`}>
            <span aria-hidden="true"><Icon className="text-secondary-bright">{item.icon}</Icon></span>
            {item.label}
          </NavLink>)}
      </nav>

      <div className="px-2.5 pb-2 space-y-0.5">
        <button onClick={openPalette} className="w-full flex items-center justify-between px-3 py-2 rounded-xl text-xs text-text-faint hover:text-text hover:bg-bg-raised/70 transition-colors">
          <span>quick jump</span>
          <kbd className="text-[10px] border border-line rounded px-1.5 py-0.5">Ctrl K</kbd>
        </button>
        <button onClick={toggleTheme} className="w-full flex items-center justify-between px-3 py-2 rounded-xl text-xs text-text-faint hover:text-text hover:bg-bg-raised/70 transition-colors">
          <span>{theme === "dark" ? "light theme" : "dark theme"}</span>
          <span>{themeGlyph}</span>
        </button>
      </div>

      <div className="px-4 py-3 text-[11px] text-text-faint flex items-center justify-between border-t border-line/50">
        <span className="truncate">{user?.username}</span>
        <button onClick={logout} className="text-text-faint hover:text-ink-red">
          logout
        </button>
      </div>
    </aside>;
}

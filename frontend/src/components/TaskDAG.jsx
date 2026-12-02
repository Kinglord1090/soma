import { useTheme } from "../ThemeContext.jsx";
const STATUS_COLOR = {
  pending: "#9AA3AF",
  running: "#FBB034",
  validating: "#4E84C4",
  retrying: "#FBB034",
  repairing: "#F15A29",
  awaiting_input: "#FBB034",
  split: "#4E84C4",
  skipped: "#9AA3AF",
  completed: "#54B948",
  failed: "#EF4135",
  cancelled: "#EF4135"
};
function computeLayers(tasks) {
  const byId = new Map(tasks.map(t => [t.id, t]));
  const layer = new Map();
  function layerOf(id, seen = new Set()) {
    if (layer.has(id)) return layer.get(id);
    if (seen.has(id)) return 0;
    seen.add(id);
    const t = byId.get(id);
    const deps = t?.depends_on || [];
    const l = deps.length === 0 ? 0 : Math.max(...deps.map(d => layerOf(d, seen))) + 1;
    layer.set(id, l);
    return l;
  }
  tasks.forEach(t => layerOf(t.id));
  return layer;
}
export default function TaskDAG({
  tasks
}) {
  const {
    theme
  } = useTheme();
  if (!tasks?.length) return null;
  const neutralEdge = theme === "dark" ? "#3E4656" : "#C7CDD6";
  const nodeFill = theme === "dark" ? "#1B1F26" : "#FFFFFF";
  const layerMap = computeLayers(tasks);
  const columns = new Map();
  tasks.forEach(t => {
    const l = layerMap.get(t.id) ?? 0;
    if (!columns.has(l)) columns.set(l, []);
    columns.get(l).push(t);
  });
  const numCols = Math.max(...columns.keys()) + 1;
  const maxRows = Math.max(...[...columns.values()].map(c => c.length));
  const colWidth = 130;
  const rowHeight = 46;
  const nodeR = 14;
  const width = numCols * colWidth;
  const height = Math.max(maxRows, 1) * rowHeight;
  const pos = new Map();
  columns.forEach((colTasks, colIdx) => {
    colTasks.forEach((t, rowIdx) => {
      const x = colIdx * colWidth + colWidth / 2;
      const y = rowIdx * rowHeight + rowHeight / 2 + (maxRows - colTasks.length) * (rowHeight / 2);
      pos.set(t.id, {
        x,
        y
      });
    });
  });
  return <div className="overflow-x-auto py-1">
      <svg width={width} height={height} className="block">
        {tasks.map(t => (t.depends_on || []).map(d => {
        const from = pos.get(d);
        const to = pos.get(t.id);
        if (!from || !to) return null;
        const fromTask = tasks.find(x => x.id === d);
        const edgeColor = fromTask && STATUS_COLOR[fromTask.status] || neutralEdge;
        const midX = (from.x + to.x) / 2;
        return <path key={`${d}-${t.id}`} d={`M ${from.x + nodeR} ${from.y} C ${midX} ${from.y}, ${midX} ${to.y}, ${to.x - nodeR} ${to.y}`} fill="none" stroke={edgeColor} strokeWidth="1.5" />;
      }))}
        {tasks.map(t => {
        const p = pos.get(t.id);
        if (!p) return null;
        const color = STATUS_COLOR[t.status] || STATUS_COLOR.pending;
        return <g key={t.id}>
              <circle cx={p.x} cy={p.y} r={nodeR} fill={nodeFill} stroke={color} strokeWidth="2" className={t.status === "running" ? "animate-pulse" : ""} />
              <text x={p.x} y={p.y + 4} textAnchor="middle" fontSize="10" fill={color} fontFamily="monospace">
                {t.id}
              </text>
            </g>;
      })}
      </svg>
    </div>;
}

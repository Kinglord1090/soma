import CopyButton from "./CopyButton.jsx";
function CodeBlock({
  lang,
  code
}) {
  return <div className="my-2 rounded-md border border-line overflow-hidden">
      <div className="flex items-center justify-between px-3 py-1.5 bg-bg-raised border-b border-line">
        <span className="text-[10px] uppercase tracking-wide text-text-faint">{lang || "text"}</span>
        <CopyButton text={code} />
      </div>
      <pre className="px-3 py-2.5 overflow-x-auto text-[13px] leading-relaxed bg-bg-panel">
        <code className="text-text">{code}</code>
      </pre>
    </div>;
}
function renderInline(text, keyPrefix) {
  const nodes = [];
  const re = /(`[^`]+`|\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\)|\*[^*]+\*)/g;
  let last = 0;
  let m;
  let i = 0;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) nodes.push(text.slice(last, m.index));
    const token = m[0];
    const key = `${keyPrefix}-${i++}`;
    if (token.startsWith("`")) {
      nodes.push(<code key={key} className="px-1 py-0.5 rounded bg-bg-raised border border-line text-secondary-bright text-[0.9em]">
          {token.slice(1, -1)}
        </code>);
    } else if (token.startsWith("**")) {
      nodes.push(<strong key={key} className="text-text font-semibold">{token.slice(2, -2)}</strong>);
    } else if (token.startsWith("[")) {
      const linkMatch = token.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
      // The text comes from a model that reads web pages, so only web and mail links are made clickable.
      const href = /^(https?:|mailto:)/i.test(linkMatch[2].trim()) ? linkMatch[2].trim() : undefined;
      nodes.push(<a key={key} href={href} target="_blank" rel="noreferrer" className="text-secondary-bright underline hover:text-secondary-bright">
          {linkMatch[1]}
        </a>);
    } else if (token.startsWith("*")) {
      nodes.push(<em key={key}>{token.slice(1, -1)}</em>);
    }
    last = re.lastIndex;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes;
}
function renderBlock(block, key) {
  const lines = block.split("\n");
  const isList = lines.every(l => /^\s*([-*]|\d+\.)\s+/.test(l)) && lines.length > 0;
  if (isList) {
    const ordered = /^\s*\d+\.\s+/.test(lines[0]);
    const items = lines.map(l => l.replace(/^\s*([-*]|\d+\.)\s+/, ""));
    const Tag = ordered ? "ol" : "ul";
    return <Tag key={key} className={`pl-5 space-y-0.5 ${ordered ? "list-decimal" : "list-disc"}`}>
        {items.map((item, i) => <li key={i}>{renderInline(item, `${key}-li-${i}`)}</li>)}
      </Tag>;
  }
  const headingMatch = block.match(/^(#{1,4})\s+(.*)$/);
  if (headingMatch) {
    const level = headingMatch[1].length;
    const sizes = {
      1: "text-base",
      2: "text-[15px]",
      3: "text-sm",
      4: "text-sm"
    };
    return <div key={key} className={`${sizes[level]} font-semibold text-text mt-1`}>
        {renderInline(headingMatch[2], key)}
      </div>;
  }
  return <p key={key} className="leading-relaxed">
      {block.split("\n").map((line, i) => <span key={i}>
          {renderInline(line, `${key}-${i}`)}
          {i < block.split("\n").length - 1 && <br />}
        </span>)}
    </p>;
}
export default function Markdown({
  text
}) {
  if (!text) return null;
  const parts = [];
  const codeRe = /```([a-zA-Z0-9_+-]*)\n?([\s\S]*?)```/g;
  let last = 0;
  let m;
  let i = 0;
  while ((m = codeRe.exec(text)) !== null) {
    if (m.index > last) {
      const before = text.slice(last, m.index).trim();
      if (before) {
        before.split(/\n\s*\n/).forEach((block, bi) => {
          if (block.trim()) parts.push(renderBlock(block.trim(), `t-${i}-${bi}`));
        });
      }
    }
    parts.push(<CodeBlock key={`c-${i}`} lang={m[1]} code={m[2].replace(/\n$/, "")} />);
    last = codeRe.lastIndex;
    i++;
  }
  if (last < text.length) {
    const rest = text.slice(last).trim();
    if (rest) {
      rest.split(/\n\s*\n/).forEach((block, bi) => {
        if (block.trim()) parts.push(renderBlock(block.trim(), `t-end-${bi}`));
      });
    }
  }
  return <div className="space-y-2">{parts}</div>;
}

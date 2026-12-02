import { useState } from "react";
import { copyText } from "../clipboard";

export default function CopyButton({ text, className = "" }) {
  const [copied, setCopied] = useState(false);
  const copy = e => {
    e.stopPropagation();
    copyText(text).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1200);
    }).catch(() => {});
  };
  return <button onClick={copy} className={`reveal text-[10px] text-text-faint hover:text-secondary-bright transition-colors ${className}`}>
      {copied ? "copied ✓" : "copy"}
    </button>;
}

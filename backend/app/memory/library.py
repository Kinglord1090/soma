"""A folder of markdown files with front matter, used for skills and retrospects."""
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from app.memory.bm25 import BM25Index, Doc

_FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n(.*)$", re.DOTALL)


@dataclass
class MdDocument:
    path: str
    title: str
    tags: list[str]
    created_at: str
    body: str
    extra: dict = None

    def __post_init__(self):
        if self.extra is None:
            self.extra = {}


def parse_md(raw: str, fallback_title: str) -> MdDocument:
    m = _FRONTMATTER_RE.match(raw)
    if not m:
        return MdDocument(path="", title=fallback_title, tags=[], created_at="", body=raw)
    fm_text, body = m.group(1), m.group(2)
    fm: dict[str, str] = {}
    for line in fm_text.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip()
    tags = [t.strip() for t in fm.get("tags", "").split(",") if t.strip()]
    known = {"title", "tags", "created_at"}
    extra = {k: v for k, v in fm.items() if k not in known}
    return MdDocument(path="", title=fm.get("title", fallback_title), tags=tags, created_at=fm.get("created_at", ""), body=body.strip(), extra=extra)


def render_md(title: str, tags: list[str], body: str, extra: dict | None = None, created_at: str | None = None) -> str:
    created = created_at or datetime.now(timezone.utc).isoformat()
    lines = [f"title: {title}", f"tags: {', '.join(tags)}", f"created_at: {created}"]
    for k, v in (extra or {}).items():
        lines.append(f"{k}: {v}")
    return "---\n" + "\n".join(lines) + f"\n---\n\n{body}\n"


class MdLibrary:
    def __init__(self, directory: str) -> None:
        self.directory = directory
        os.makedirs(directory, exist_ok=True)

    def list_files(self) -> list[str]:
        return sorted(f for f in os.listdir(self.directory) if f.endswith(".md"))

    def load(self, filename: str) -> MdDocument:
        with open(os.path.join(self.directory, filename), "r", encoding="utf-8", errors="replace") as f:
            doc = parse_md(f.read(), fallback_title=filename)
        doc.path = filename
        return doc

    def save(self, filename: str, title: str, tags: list[str], body: str, extra: dict | None = None, created_at: str | None = None) -> None:
        with open(os.path.join(self.directory, filename), "w", encoding="utf-8") as f:
            f.write(render_md(title, tags, body, extra=extra, created_at=created_at))

    def delete(self, filename: str) -> None:
        p = os.path.join(self.directory, filename)
        if os.path.exists(p):
            os.remove(p)

    def build_index(self) -> BM25Index:
        docs = []
        for fn in self.list_files():
            d = self.load(fn)
            docs.append(Doc(id=fn, text=f"{d.title}\n{d.body}", tags=d.tags))
        return BM25Index(docs)

    def search(self, query: str, tags: list[str] | None = None, top_k: int = 5, recency_bias: bool = False) -> list[MdDocument]:
        index = self.build_index()
        results = index.search(query, tags=tags, top_k=top_k * 2 if recency_bias else top_k)
        docs = [self.load(doc.id) for doc, _score in results]
        if recency_bias:
            docs.sort(key=lambda d: d.created_at, reverse=True)
            docs = docs[:top_k]
        return docs

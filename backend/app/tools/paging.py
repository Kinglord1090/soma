"""Large tool output, read one chunk at a time. Only the chunk being read is shown in full; when the
model moves on it leaves a one-line note and a 0-1 confidence for the chunk it's leaving, which then
stands in for that chunk's text in the tool log. Output can also be parked to fit the context window.
Nothing is dropped: any chunk can be reopened with read_more."""
from app.tools.base import ToolResult

CHUNK_TOKEN_BUDGET = 4_000
STALE_SNAPSHOT = "[snapshot omitted: superseded by a newer browser snapshot]"
_BREAK_CHARS = " ,;}]>"


def _cost(text: str) -> int:
    """Size in thirds of a token, matching token_budget.estimate_tokens: 1 per ASCII char, 6 per other char."""
    ascii_chars = len(text.encode("ascii", "ignore"))
    return ascii_chars + (len(text) - ascii_chars) * 6


def _split_long_line(line: str, budget: int) -> list[str]:
    """Cuts a line too big for one chunk into pieces of at most `budget`, at a space/comma/bracket near the limit
    when there is one (a minified page or a raw JSON response can be one enormous line)."""
    pieces = []
    start = 0
    while start < len(line):
        units, i = 0, start
        while i < len(line):
            c = 1 if ord(line[i]) < 128 else 6
            if units + c > budget:
                break
            units += c
            i += 1
        if i >= len(line):
            pieces.append(line[start:])
            break
        floor = start + max(1, (i - start) * 4 // 5)
        brk = max(line.rfind(ch, floor, i) for ch in _BREAK_CHARS)
        cut = brk + 1 if brk >= floor else max(i, start + 1)
        pieces.append(line[start:cut])
        start = cut
    return pieces


def paginate(text: str, budget_tokens: int = CHUNK_TOKEN_BUDGET) -> list[str]:
    """Chunks of at most `budget_tokens` (estimated); ''.join(chunks) == text exactly."""
    budget = budget_tokens * 3
    lines = text.split("\n")
    segments: list[str] = []
    for k, line in enumerate(lines):
        nl = "\n" if k < len(lines) - 1 else ""
        if _cost(line) + len(nl) <= budget:
            segments.append(line + nl)
        else:
            pieces = _split_long_line(line, budget - 1)
            pieces[-1] += nl
            segments.extend(pieces)
    pages: list[str] = []
    current: list[str] = []
    size = 0
    for seg in segments:
        c = _cost(seg)
        if current and size + c > budget:
            pages.append("".join(current))
            current, size = [], 0
        current.append(seg)
        size += c
    pages.append("".join(current))
    return pages


class PagedOutputs:
    """One task's large outputs. `log_index` is where the open chunk sits in the tool log, so the
    chunk being left can be swapped for its note in place. `open` is None for parked output."""

    def __init__(self, chunk_tokens: int = CHUNK_TOKEN_BUDGET) -> None:
        self.chunk_tokens = chunk_tokens
        self._refs: dict[int, dict] = {}

    def _add(self, text: str, open_chunk, log_index, browser: bool) -> int:
        ref = len(self._refs) + 1
        self._refs[ref] = {"pages": paginate(text, self.chunk_tokens), "open": open_chunk, "log_index": log_index,
                           "notes": {}, "browser": browser, "stale": False}
        return ref

    def page(self, text: str, log_index: int, browser: bool = False) -> str:
        if _cost(text) <= self.chunk_tokens * 3:
            return text
        return self._show(self._add(text, 1, log_index, browser), 1)

    def park_entry(self, tool_log: list[dict], i: int) -> None:
        """Moves a tool-log entry's output out of the prompt to fit the context window; read_more reopens it."""
        e = tool_log[i]
        for ref, st in self._refs.items():
            if st["log_index"] == i and st["open"] is not None and not st["stale"]:
                k, n = st["open"], len(st["pages"])
                st["open"], st["log_index"] = None, None
                tool_log[i] = {**e, "output": f"[output ref={ref}, chunk {k}/{n}, parked to fit the context window — reopen with read_more(ref={ref}, chunk={k})]", "chunk_note": True}
                return
        ref = self._add(str(e["output"]), None, None, e["tool"].startswith("browser_"))
        n = len(self._refs[ref]["pages"])
        tool_log[i] = {**e, "output": f"[output ref={ref} ({n} chunk(s)), parked to fit the context window — reopen with read_more(ref={ref}, chunk=1)]", "chunk_note": True}

    def park_text(self, text: str, label: str) -> str:
        """Parks a prompt section (dependency outputs, conversation history); returns the line that replaces it."""
        ref = self._add(text, None, None, False)
        n = len(self._refs[ref]["pages"])
        return f"[{label} parked to fit the context window ({n} chunk(s)) — read them with read_more(ref={ref}, chunk=1)]"

    def supersede_browser(self, tool_log: list[dict]) -> None:
        """A new browser call makes earlier page reads out of date, including the chunk still open."""
        for st in self._refs.values():
            if st["browser"] and not st["stale"]:
                if st["open"] is not None:
                    i = st["log_index"]
                    tool_log[i] = {**tool_log[i], "output": STALE_SNAPSHOT}
                st["stale"] = True

    def read_more(self, args: dict, tool_log: list[dict], log_index: int) -> tuple[bool, str]:
        try:
            ref, chunk = int(args.get("ref")), int(args.get("chunk"))
        except (TypeError, ValueError):
            return False, "read_more needs integer `ref` and `chunk`"
        st = self._refs.get(ref)
        if st is None:
            return False, f"no paged output with ref {ref} in this task"
        if st["stale"]:
            return False, f"output {ref} was a page read that is now out of date — read the page again"
        n, cur = len(st["pages"]), st["open"]
        if not 1 <= chunk <= n:
            return False, f"chunk out of range: output {ref} has {n} chunk(s)"
        if cur is not None:
            if chunk == cur:
                return False, f"chunk {chunk} of output {ref} is already open above"
            note = str(args.get("note") or "").strip()
            try:
                confidence = float(args.get("confidence"))
            except (TypeError, ValueError):
                confidence = -1.0
            if not note or not 0.0 <= confidence <= 1.0:
                return False, (f"before leaving chunk {cur} of output {ref}, pass `note` (one line: what it holds, or why it "
                               f"isn't enough) and `confidence` (0.0-1.0: how well it answers the task)")
            st["notes"][cur] = (confidence, note)
            i = st["log_index"]
            tool_log[i] = {**tool_log[i], "output": f"[output ref={ref}, chunk {cur}/{n} — read; confidence {confidence:.1f}: {note}]", "chunk_note": True}
        st["open"], st["log_index"] = chunk, log_index
        return True, self._show(ref, chunk)

    def _show(self, ref: int, chunk: int) -> str:
        st = self._refs[ref]
        pages = st["pages"]
        n = len(pages)
        unread = [k for k in range(1, n + 1) if k != chunk and k not in st["notes"]]
        if unread:
            nxt = next((k for k in unread if k > chunk), unread[0])
            hint = (f"If this chunk is enough for the task, carry on without reading more. Otherwise call "
                    f"read_more(ref={ref}, chunk={nxt}, note=..., confidence=...), where note and confidence describe THIS chunk.")
        else:
            scores = ", ".join(f"chunk {k}: {c:.1f}" for k, (c, _) in sorted(st["notes"].items(), key=lambda kv: -kv[1][0]))
            hint = (f"All {n} chunks seen. Your scores for the others: {scores or '(none yet)'}. If this chunk isn't enough, "
                    f"reopen the best one with read_more (with a note and confidence for this one).")
        if chunk < n and not pages[chunk - 1].endswith("\n"):
            hint += f" This chunk ends mid-line; the line continues in chunk {chunk + 1}."
        return f"[output ref={ref}, chunk {chunk}/{n}] {hint}\n\n{pages[chunk - 1]}"


def read_more(ref: int, chunk: int, note: str = "", confidence: float | None = None) -> ToolResult:
    """Placeholder so the registry can describe the tool; the executor serves it from the task's PagedOutputs."""
    return ToolResult(False, "", "read_more is only available inside a task")

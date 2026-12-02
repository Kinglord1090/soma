"""Browser tools (Playwright): per-run sessions, compact page reads, and the navigation whitelist guard."""
import asyncio
import difflib
import re
import time
from urllib.parse import urlparse

from app.tools.base import ToolResult

SESSION_TTL_SECONDS = 30 * 60

_playwright = None
_browser = None
_launch_lock = asyncio.Lock()

_sessions: dict[str, dict] = {}

_AX_INTERESTING_ROLES = {
    "button", "link", "checkbox", "radio", "textbox", "combobox", "listbox",
    "option", "menuitem", "menuitemcheckbox", "menuitemradio", "switch",
    "slider", "spinbutton", "searchbox", "tab", "treeitem",
}

_HEURISTIC_CANDIDATE_SELECTOR = "div, span, li, td, p, section, article, label, img, svg"

_MERGE_AND_STAMP_JS = """
(args) => {
  const [heuristicSel, axNames] = args;
  // visible, and (when wantPointer) styled as clickable or draggable; one style lookup per element
  const isVisible = (e, wantPointer) => {
    if (e.getClientRects().length === 0) return false;
    const style = getComputedStyle(e);
    if (style.visibility === 'hidden' || style.display === 'none') return false;
    return !wantPointer || style.cursor === 'pointer' || e.getAttribute('draggable') === 'true';
  };
  const heuristicLabel = (e) => (
    e.innerText || e.getAttribute('aria-label') || e.textContent || ''
  ).trim().slice(0, 60);
  
  
  const editableLabel = (e) => {
    const placeholder = e.getAttribute('aria-label') || e.getAttribute('data-placeholder') ||
      e.getAttribute('data-slate-placeholder') || e.getAttribute('placeholder') || '';
    if (placeholder) return placeholder.trim().slice(0, 60);
    const current = (e.innerText || e.textContent || '').trim();
    return current ? `(currently contains: '${current.slice(0, 40)}')` : '(empty)';
  };

  const axEls = Array.from(document.querySelectorAll('[data-soma-ax]'));
  const axSet = new Set(axEls);
  // every element that contains an accessibility element, so "contains one?" is a lookup, not a scan
  const axAncestors = new Set();
  for (const a of axEls) {
    for (let p = a.parentElement; p && !axAncestors.has(p); p = p.parentElement) axAncestors.add(p);
  }
  const insideAny = (e, set) => {
    for (let p = e.parentElement; p; p = p.parentElement) if (set.has(p)) return true;
    return false;
  };
  // skipped: accessibility elements themselves, and anything inside or around one
  const overlapsAx = (e) => axSet.has(e) || axAncestors.has(e) || e.closest('[data-soma-ax]');

  const accepted = new Set();
  for (const e of document.querySelectorAll(heuristicSel)) {
    if (overlapsAx(e) || insideAny(e, accepted)) continue;
    if (!isVisible(e, true)) continue;
    const lbl = heuristicLabel(e);
    if (!lbl) continue;
    accepted.add(e);
    e.setAttribute('data-soma-heuristic-label', lbl);
  }

  const editable = new Set();
  for (const e of document.querySelectorAll('[contenteditable="true"], [contenteditable=""]')) {
    if (overlapsAx(e) || insideAny(e, editable)) continue;
    if (!isVisible(e, false)) continue;
    editable.add(e);
    e.setAttribute('data-soma-editable-label', editableLabel(e));
  }

  // Native <option>s aren't acted on individually (browser_act "select" takes a value on the <select>),
  // so they're listed inline on their <select> instead of as one element line each.
  const isNativeOption = (e) => e.tagName === 'OPTION' && e.closest('select');
  for (const e of axEls) if (isNativeOption(e)) e.removeAttribute('data-soma-ax');
  const impliedRole = (e) => {
    const t = e.tagName.toLowerCase();
    if (t === 'button') return 'button';
    if (t === 'a') return 'link';
    if (t === 'select') return e.multiple || e.size > 1 ? 'listbox' : 'combobox';
    if (t === 'textarea') return 'textbox';
    // <input> is deliberately never implied: its type (text/checkbox/radio/...) isn't visible from the tag
    return null;
  };
  const optionLabel = (o) => (o.label || o.textContent || '').trim();

  const all = [...axEls, ...accepted, ...editable].filter(e => !isNativeOption(e)).sort((x, y) => {
    const pos = x.compareDocumentPosition(y);
    return (pos & Node.DOCUMENT_POSITION_FOLLOWING) ? -1 : 1;
  });

  const lines = all.map((e, i) => {
    const axKey = e.getAttribute('data-soma-ax');
    e.removeAttribute('data-soma-ax');
    e.setAttribute('data-soma-el', String(i));
    if (axKey !== null) {
      const info = axNames[axKey];
      const disabledNote = info.disabled ? ' (disabled)' : '';
      const roleNote = info.role === impliedRole(e) ? '' : ` role=${info.role}`;
      const names = [info.name.trim()];
      let optionsNote = '';
      if (e.tagName === 'SELECT') {
        const labels = Array.from(e.options).map(optionLabel);
        names.push(...labels);
        const selected = e.selectedOptions[0];
        optionsNote = ` options: ${labels.join(' | ')}` + (selected ? ` (selected: ${optionLabel(selected)})` : '');
      }
      return {line: `[${i}] <${e.tagName.toLowerCase()}>${roleNote} '${info.name.trim().slice(0, 60)}'${disabledNote}${optionsNote}`, names};
    }
    if (e.hasAttribute('data-soma-editable-label')) {
      const lbl = e.getAttribute('data-soma-editable-label');
      e.removeAttribute('data-soma-editable-label');
      return {line: `[${i}] <${e.tagName.toLowerCase()}> role=textbox (contenteditable) ${lbl}`, names: [lbl]};
    }
    const lbl = e.getAttribute('data-soma-heuristic-label') || '';
    e.removeAttribute('data-soma-heuristic-label');
    return {line: `[${i}] <${e.tagName.toLowerCase()}> '${lbl}'`, names: [lbl]};
  });
  return lines;
}
"""


async def _get_interactive_elements(page) -> list[dict]:
    cdp = await page.context.new_cdp_session(page)
    try:
        await cdp.send("DOM.enable")
        await cdp.send("Accessibility.enable")
        await cdp.send("DOM.getDocument", {"depth": 0})
        tree = await cdp.send("Accessibility.getFullAXTree")

        ax_accepted = []
        for node in tree.get("nodes", []):
            role = (node.get("role") or {}).get("value")
            if role not in _AX_INTERESTING_ROLES or node.get("ignored"):
                continue
            backend_id = node.get("backendDOMNodeId")
            if not backend_id:
                continue
            name = (node.get("name") or {}).get("value") or ""
            props = {p["name"]: p["value"].get("value") for p in node.get("properties", [])}
            ax_accepted.append({"backend_id": backend_id, "role": role, "name": name, "disabled": bool(props.get("disabled"))})

        ax_names: dict[str, dict] = {}
        if ax_accepted:
            pushed = await cdp.send("DOM.pushNodesByBackendIdsToFrontend", {"backendNodeIds": [a["backend_id"] for a in ax_accepted]})
            # sent together: one round trip after another made pages with thousands of controls slow to read
            stamped = await asyncio.gather(*(
                cdp.send("DOM.setAttributeValue", {"nodeId": node_id, "name": "data-soma-ax", "value": str(i)})
                for i, node_id in enumerate(pushed["nodeIds"])
            ), return_exceptions=True)
            for i, (info, result) in enumerate(zip(ax_accepted, stamped)):
                if not isinstance(result, Exception):
                    ax_names[str(i)] = {"role": info["role"], "name": info["name"], "disabled": info["disabled"]}
    finally:
        await cdp.detach()

    return await page.evaluate(_MERGE_AND_STAMP_JS, [_HEURISTIC_CANDIDATE_SELECTOR, ax_names])


async def _get_browser():
    global _playwright, _browser
    if _browser is not None:
        return _browser
    async with _launch_lock:
        if _browser is not None:
            return _browser
        from playwright.async_api import async_playwright

        _playwright = await async_playwright().start()
        # no popups/new tabs: the model can only see one page, and a popup first request would race the guard
        _browser = await _playwright.chromium.launch(headless=True, args=["--block-new-web-contents"])
        return _browser


async def shutdown() -> None:
    global _playwright, _browser
    for session_id in list(_sessions.keys()):
        await _close_session(session_id)
    if _browser is not None:
        await _browser.close()
        _browser = None
    if _playwright is not None:
        await _playwright.stop()
        _playwright = None


def parse_whitelist_pattern(pattern: str) -> tuple[str | None, str, int | None, str]:
    p = pattern.strip()
    scheme = None
    if "://" in p:
        scheme, p = p.split("://", 1)
        scheme = scheme.lower()
    host_port, _, path = p.partition("/")
    path = "/" + path if path else ""
    path = path.rstrip("/")
    host, port = host_port, None
    if ":" in host_port:
        maybe_host, maybe_port = host_port.rsplit(":", 1)
        if maybe_port.isdigit():
            host, port = maybe_host, int(maybe_port)
    return scheme, host.lower(), port, path


def dedup_key(pattern: str) -> tuple[str | None, str, int | None, str]:
    return parse_whitelist_pattern(pattern)


def domain_allowed(url: str, whitelist: list[str]) -> bool:
    """Is `url` covered by a whitelist entry?

    Matching is by origin: scheme (if the entry gives one), host (or a subdomain of it) and port
    (if given). An entry's path is NOT a restriction — `https://site.example/app/start` whitelists all
    of https://site.example and names /app/start as the page to start from."""
    parsed = urlparse(url)
    url_host, url_port, url_scheme = (parsed.hostname or "").lower(), parsed.port, parsed.scheme
    for pattern in whitelist:
        p_scheme, p_host, p_port, _path = parse_whitelist_pattern(pattern)
        if not (url_host == p_host or url_host.endswith("." + p_host)):
            continue
        if p_scheme and p_scheme != url_scheme:
            continue
        if p_port is not None and p_port != url_port:
            continue
        return True
    return False


# The first run to use a chat's browser owns the chat's shared session (which outlives the run, so a
# follow-up prompt keeps its logged-in page). A run that starts while another still holds it gets a
# private session of its own, closed when that run ends.
_shared_session_owner: dict[str, str] = {}


def lease_session(chat_id: str, run_id: str | None) -> str:
    """The session id this run should drive its browser with."""
    owner = _shared_session_owner.setdefault(chat_id, run_id or "")
    return chat_id if owner == (run_id or "") else f"{chat_id}:{run_id}"


async def release_run(chat_id: str, run_id: str) -> None:
    if _shared_session_owner.get(chat_id) == run_id:
        del _shared_session_owner[chat_id]
    await _close_session(f"{chat_id}:{run_id}")


def active_session_info(session_id: str) -> dict | None:
    session = _sessions.get(session_id)
    if session is None:
        return None
    if time.time() - session["last_used"] > SESSION_TTL_SECONDS:
        _sessions.pop(session_id, None)
        return None
    return {"url": session["url"], "idle_seconds": int(time.time() - session["last_used"])}


async def _close_session(session_id: str) -> None:
    session = _sessions.pop(session_id, None)
    if not session:
        return
    try:
        await session["context"].close()
    except Exception:
        pass


async def sweep_idle_sessions() -> None:
    now = time.time()
    for session_id, session in list(_sessions.items()):
        if now - session["last_used"] > SESSION_TTL_SECONDS:
            await _close_session(session_id)


_PUNCT_ONLY = " \t|·•-–—,:;/"


def _compact_text(text: str, names: list[str]) -> str:
    """Visible text minus what the interactive-element list already says.

    Collapses runs of spaces and blank lines, and drops any line made up entirely of
    element labels (nav bars, button rows, option lists) since those appear — with
    their [N] index — in the element list right after. Lines mixing labels with other
    text are kept whole."""
    labels = sorted({n for n in names if len(n) >= 2}, key=len, reverse=True)
    label_re = re.compile("|".join(map(re.escape, labels))) if labels else None
    out: list[str] = []
    for raw in text.splitlines():
        line = re.sub(r"[ \t]+", " ", raw).strip()
        if not line:
            if out and out[-1]:
                out.append("")
            continue
        if label_re is not None:
            rest, prev = line, None
            while rest != prev:  # removing one label can join the two halves of another
                prev, rest = rest, label_re.sub("", rest)
            if not rest.strip(_PUNCT_ONLY):
                continue
        out.append(line)
    return "\n".join(out).strip()


async def _snapshot(page) -> str:
    title = await page.title()
    text = await page.inner_text("body")
    elements = await _get_interactive_elements(page)
    text = _compact_text(text, [n for e in elements for n in e["names"]])
    return f"URL: {page.url}\nTitle: '{title}'\n\nVisible text:\n{text}\n\nInteractive elements:\n" + "\n".join(e["line"] for e in elements)


def _diff_snapshots(old: str, new: str) -> str:
    if old == new:
        return "(no visible change)"
    diff = list(difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=1))
    diff = [line for line in diff if not (line.startswith("---") or line.startswith("+++"))]
    text = "\n".join(diff)
    if not text:
        return "(no visible change)"
    # when most of the page changed, the diff (old and new lines) costs more than the page itself
    if len(text) >= len(new):
        return f"(most of the page changed; here it is in full)\n{new}"
    return text


async def _install_guard(context, page, guard: dict) -> None:
    """Deterministic whitelist enforcement for the session's page, below Playwright's routing.

    Chrome DevTools' Fetch domain pauses every top-level document request *including each
    redirect hop* before it leaves the browser (Playwright's own page.route() does not see
    redirect hops). A paused request is continued only if it is http(s) to a whitelisted host;
    anything else is answered with an empty 204, which leaves the page exactly where it was.
    That covers link clicks, form submits, JS `location=`, meta refresh and server redirects;
    popups can't race the guard because the browser is launched with --block-new-web-contents.
    Page-initiated subresources (scripts, images, XHR, iframes) are not the model's doing and
    load normally. Anything that goes wrong deciding fails closed."""
    cdp = await context.new_cdp_session(page)
    main_frame_id = (await cdp.send("Page.getFrameTree"))["frameTree"]["frame"]["id"]

    async def on_paused(event: dict) -> None:
        url = event["request"]["url"]
        try:
            top_level = event.get("frameId") == main_frame_id
            allowed = not top_level or (urlparse(url).scheme in ("http", "https") and domain_allowed(url, guard["whitelist"]))
            if allowed:
                await cdp.send("Fetch.continueRequest", {"requestId": event["requestId"]})
                return
            guard["blocked"].append(url)
            await cdp.send("Fetch.fulfillRequest", {"requestId": event["requestId"], "responseCode": 204, "responseHeaders": []})
        except Exception:
            guard["blocked"].append(url)
            try:
                await cdp.send("Fetch.failRequest", {"requestId": event["requestId"], "errorReason": "BlockedByClient"})
            except Exception:
                pass  # page/session already gone

    cdp.on("Fetch.requestPaused", lambda event: asyncio.ensure_future(on_paused(event)))
    await cdp.send("Fetch.enable", {"patterns": [{"urlPattern": "*", "resourceType": "Document", "requestStage": "Request"}]})


def _blocked_note(guard: dict) -> str:
    if not guard["blocked"]:
        return ""
    hosts = sorted({urlparse(u).hostname or u for u in guard["blocked"]})
    guard["blocked"].clear()
    return f"Blocked — not whitelisted: {', '.join(hosts)}. Use propose_whitelist_change if the task genuinely needs it."


def _refresh_guard(session: dict, whitelist: list[str] | None) -> None:
    if whitelist is not None:
        session["guard"]["whitelist"] = list(whitelist)


async def _page_still_allowed(session: dict) -> ToolResult | None:
    """If the page the session is sitting on is no longer whitelisted (entry removed mid-run), refuse."""
    url = session["page"].url
    if url.startswith(("http://", "https://")) and not domain_allowed(url, session["guard"]["whitelist"]):
        host = urlparse(url).hostname
        await session["page"].goto("about:blank")
        return ToolResult(False, "", f"the page this session is on ({host}) is no longer whitelisted, so it was closed. Use propose_whitelist_change to request it again.")
    return None


async def _ensure_session(session_id: str, url: str, whitelist: list[str]):
    if not domain_allowed(url, whitelist):
        raise ValueError(f"domain not in whitelist: {urlparse(url).hostname}. Use propose_whitelist_change first.")

    existing = _sessions.get(session_id)
    if existing and (time.time() - existing["last_used"]) <= SESSION_TTL_SECONDS:
        _refresh_guard(existing, whitelist)
        try:
            await existing["page"].goto(url, wait_until="domcontentloaded", timeout=30_000)
        except Exception as e:
            note = _blocked_note(existing["guard"])
            await _close_session(session_id)
            if note:
                raise ValueError(note) from e
            raise
        existing["last_used"] = time.time()
        existing["url"] = url
        return existing, True

    if existing:
        await _close_session(session_id)

    browser = await _get_browser()
    guard = {"whitelist": list(whitelist), "blocked": []}
    # ignore_https_errors is deliberate: SOMA is local-first, and intranet/local sites often have self-signed certs.
    # service workers could fetch outside the guard's view, so they're off
    context = await browser.new_context(ignore_https_errors=True, service_workers="block")
    page = await context.new_page()
    try:
        await _install_guard(context, page, guard)
        await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
    except Exception as e:
        note = _blocked_note(guard)
        await context.close()
        if note:
            raise ValueError(note) from e
        raise
    session = {"context": context, "page": page, "guard": guard, "last_snapshot": "", "last_used": time.time(), "url": url}
    _sessions[session_id] = session
    return session, False


async def browser_open(url: str, whitelist: list[str], session_id: str | None = None) -> ToolResult:
    if not session_id:
        return ToolResult(False, "", "internal error: session_id was not provided")
    try:
        # Read before _ensure_session, which overwrites the session's url.
        existing = _sessions.get(session_id)
        old_url = existing.get("url") if existing else None
        old_snapshot = existing.get("last_snapshot") if existing else None

        session, reused = await _ensure_session(session_id, url, whitelist)
        snapshot = await _snapshot(session["page"])
        blocked = _blocked_note(session["guard"])
        if blocked:
            snapshot += f"\n\n{blocked}"
        session["last_snapshot"] = snapshot
        note = "reused the already-open session for this chat" if reused else "opened a new session"
        # Only diff when re-opening the page the session is already on; a different page gets a full snapshot.
        if reused and old_snapshot and old_url == url:
            diff = _diff_snapshots(old_snapshot, snapshot)
            return ToolResult(True, f"{note}\nStill on '{url}' — page change since last look:\n{diff}")
        return ToolResult(True, f"{note}\nOpened '{url}'\n\n{snapshot}")
    except Exception as e:
        return ToolResult(False, "", str(e))


async def browser_read(session_id: str | None = None, full: bool = False, whitelist: list[str] | None = None) -> ToolResult:
    """Reads the current page. By default returns only what changed since the last read or action; full=True re-reads everything."""
    session = _sessions.get(session_id) if session_id else None
    if not session or (time.time() - session["last_used"]) > SESSION_TTL_SECONDS:
        return ToolResult(False, "", "no active browser session for this chat — call browser_open first")
    try:
        _refresh_guard(session, whitelist)
        if (violation := await _page_still_allowed(session)) is not None:
            return violation
        snapshot = await _snapshot(session["page"])
        old_snapshot = session.get("last_snapshot")
        session["last_snapshot"] = snapshot
        session["last_used"] = time.time()
        blocked = _blocked_note(session["guard"])
        blocked_line = f"\n\n{blocked}" if blocked else ""
        if old_snapshot is not None and not full:
            diff = _diff_snapshots(old_snapshot, snapshot)
            return ToolResult(True, f"Page change since last read/action:\n{diff}{blocked_line}")
        return ToolResult(True, snapshot + blocked_line)
    except Exception as e:
        return ToolResult(False, "", str(e))


async def browser_act(
    action: str,
    element_index: int | None = None,
    target: str | None = None,
    value: str | None = None,
    to_element_index: int | None = None,
    to_target: str | None = None,
    session_id: str | None = None,
    whitelist: list[str] | None = None,
) -> ToolResult:
    session = _sessions.get(session_id) if session_id else None
    if not session or (time.time() - session["last_used"]) > SESSION_TTL_SECONDS:
        return ToolResult(False, "", "no active browser session for this chat — call browser_open first")
    page = session["page"]
    try:
        _refresh_guard(session, whitelist)
        if (violation := await _page_still_allowed(session)) is not None:
            return violation

        def resolve(idx, sel):
            if idx is not None:
                return page.locator(f'[data-soma-el="{idx}"]')
            if sel:
                return page.locator(sel)
            return None

        locator = resolve(element_index, target)
        if locator is None and action not in ("press_key", "scroll"):
            return ToolResult(False, "", "must provide either element_index (from the last browser_read) or target (a CSS selector)")

        if action == "click":
            await locator.click(timeout=10_000)
        elif action == "double_click":
            await locator.dblclick(timeout=10_000)
        elif action == "right_click":
            await locator.click(timeout=10_000, button="right")
        elif action == "hover":
            await locator.hover(timeout=10_000)
        elif action == "type":
            await locator.fill(value or "", timeout=10_000)
        elif action == "press_key":
            if not value:
                return ToolResult(False, "", "press_key needs `value` set to a key name or combo, e.g. 'Enter' or 'Control+a'")
            if locator is not None:
                await locator.press(value, timeout=10_000)
            else:
                await page.keyboard.press(value)
        elif action == "check":
            await locator.check(timeout=10_000)
        elif action == "uncheck":
            await locator.uncheck(timeout=10_000)
        elif action == "select":
            await locator.select_option(value or "", timeout=10_000)
        elif action == "scroll":
            try:
                delta = int(value) if value else 400
            except ValueError:
                return ToolResult(False, "", f"scroll needs `value` to be an integer pixel amount (positive=down, negative=up), got: {value!r}")
            await page.mouse.wheel(0, delta)
        elif action == "scroll_into_view":
            await locator.scroll_into_view_if_needed(timeout=10_000)
        elif action == "drag_to":
            dest = resolve(to_element_index, to_target)
            if dest is None:
                return ToolResult(False, "", "drag_to needs a destination — set to_element_index or to_target")
            await locator.drag_to(dest, timeout=10_000)
        else:
            return ToolResult(False, "", f"unknown action: {action}")

        new_snapshot = await _snapshot(page)
        old_snapshot = session.get("last_snapshot", "")
        diff = _diff_snapshots(old_snapshot, new_snapshot)
        session["last_snapshot"] = new_snapshot
        session["last_used"] = time.time()
        session["url"] = page.url

        if element_index is not None:
            target_desc = f"element [{element_index}]"
        elif target:
            target_desc = f"'{target}'"
        else:
            target_desc = "the page" if action == "scroll" else "the focused element"
        blocked = _blocked_note(session["guard"])
        blocked_line = f"\n\n{blocked}" if blocked else ""
        return ToolResult(True, f"{action} on {target_desc} ok\n\nPage change after action:\n{diff}{blocked_line}")
    except Exception as e:
        return ToolResult(False, "", str(e))


async def browser_close(session_id: str | None = None) -> ToolResult:
    if not session_id or session_id not in _sessions:
        return ToolResult(False, "", "no active browser session for this chat")
    await _close_session(session_id)
    return ToolResult(True, "closed the browser session for this chat")

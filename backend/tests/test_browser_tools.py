"""Browser tools against a local page served on 127.0.0.1 (no internet needed).

The whitelist tests use `127.0.0.1` as the allowed site and `localhost` as the "other" site:
same server, different hostname, so what reaches the server (and what the browser ends up on)
shows exactly what the guard let through. Skipped if Playwright's Chromium isn't installed
(`playwright install chromium`).
"""
import asyncio
import http.server
import threading

import pytest

from app.tools import browser

PAGE = """<!doctype html><html><head><title>Test Page</title></head><body>
<h1>Hello SOMA</h1>
<button onclick="out.textContent='button clicked'">Click me</button>
<input id="t" placeholder="your name" aria-label="Name box" oninput="out.textContent='typed:'+this.value">
<label><input type="checkbox" id="c" onchange="out.textContent='checked:'+this.checked"> Agree</label>
<select id="s" aria-label="Color" onchange="out.textContent='color:'+this.value">
  <option value="r">Red</option><option value="g">Green</option></select>
<div style="cursor:pointer" onclick="out.textContent='div clicked'">Fake button div</div>
<div id="ce" contenteditable="true" data-placeholder="type message" oninput="out.textContent='ce:'+this.innerText"></div>
<a href="/two.html">Go two</a>
<p id="out">nothing yet</p>
<script>var out = document.getElementById('out');</script>
</body></html>"""

LINKS = """<!doctype html><html><head><title>Links</title></head><body>
<a href="__OTHER__/two.html">External link</a>
<button onclick="location.href='__OTHER__/two.html'">JS nav</button>
<button onclick="window.open('__OTHER__/two.html')">Popup</button>
<a href="file:///C:/Windows/win.ini">File link</a>
<a href="/redirect">Redirecting link</a>
<a href="/two.html">Same site link</a>
<form action="__OTHER__/two.html" method="get"><input name="q"><button type="submit">Submit form</button></form>
<img src="__OTHER__/pixel.png" width="1" height="1">
</body></html>"""

PAGE_TWO = """<!doctype html><html><head><title>Two</title></head><body><h1>Page Two</h1>
<a href="__OTHER__/links.html">Back to the other host</a></body></html>"""
PIXEL = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        port = self.server.server_address[1]
        host = self.headers.get("Host", "").split(":")[0]
        other = "localhost" if host == "127.0.0.1" else "127.0.0.1"
        self.server.hits.append((host, self.path.split("?")[0]))
        if self.path.startswith("/redirect"):
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{port}/two.html")
            self.end_headers()
            return
        if self.path == "/pixel.png":
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.end_headers()
            self.wfile.write(PIXEL)
            return
        html = {"/two.html": PAGE_TWO, "/links.html": LINKS}.get(self.path.split("?")[0], PAGE)
        body = html.replace("__OTHER__", f"http://{other}:{port}").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class Site:
    def __init__(self):
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.hits = []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.hits = self.server.hits

    def reached(self, host: str, path: str) -> bool:
        return (host, path) in self.hits


@pytest.fixture(scope="module")
def _server():
    site = Site()
    yield site
    site.server.shutdown()


@pytest.fixture
async def tools(_server):
    try:
        await browser._get_browser()
    except Exception as e:  # Chromium not installed / can't launch
        await browser.shutdown()
        pytest.skip(f"Chromium unavailable: {str(e)[:80]}")
    _server.hits.clear()
    yield _server
    await browser.shutdown()


def _index_of(read_output: str, label: str) -> int:
    for line in read_output.splitlines():
        if line.startswith("[") and (f"'{label}'" in line or line.rstrip().endswith(label)):
            return int(line[1:line.index("]")])
    raise AssertionError(f"no interactive element labelled {label!r} in:\n{read_output}")


WL = ["127.0.0.1"]
BOTH = ["127.0.0.1", "localhost"]


# ---- basic behaviour ------------------------------------------------------

async def test_open_lists_text_and_all_element_kinds(tools):
    res = await browser.browser_open(f"{tools.url}/", WL, session_id="c")
    assert res.success
    out = res.output
    assert "Title: 'Test Page'" in out and "Hello SOMA" in out
    for expected in ("<button> 'Click me'", "<input> role=textbox 'Name box'", "<input> role=checkbox 'Agree'",
                     "<select> 'Color' options: Red | Green (selected: Red)", "<div> 'Fake button div'",
                     "role=textbox (contenteditable) type message", "<a> 'Go two'"):
        assert expected in out, expected


async def test_act_click_type_check_select_and_diff(tools):
    read = (await browser.browser_open(f"{tools.url}/", WL, session_id="c")).output

    res = await browser.browser_act("click", element_index=_index_of(read, "Click me"), session_id="c", whitelist=WL)
    assert res.success and "button clicked" in res.output

    res = await browser.browser_act("type", element_index=_index_of(read, "Name box"), value="Ada", session_id="c", whitelist=WL)
    assert res.success and "typed:Ada" in res.output

    res = await browser.browser_act("check", element_index=_index_of(read, "Agree"), session_id="c", whitelist=WL)
    assert res.success and "checked:true" in res.output

    res = await browser.browser_act("select", element_index=_index_of(read, "Color"), value="g", session_id="c", whitelist=WL)
    assert res.success and "color:g" in res.output

    res = await browser.browser_act("click", element_index=_index_of(read, "Fake button div"), session_id="c", whitelist=WL)
    assert res.success and "div clicked" in res.output


async def test_act_contenteditable_and_press_key(tools):
    read = (await browser.browser_open(f"{tools.url}/", WL, session_id="c")).output
    res = await browser.browser_act("type", element_index=_index_of(read, "type message"), value="hi there", session_id="c")
    assert res.success and "ce:hi there" in res.output
    assert (await browser.browser_act("press_key", value="Escape", session_id="c")).success


async def test_navigation_via_same_site_link_and_read_diff(tools):
    read = (await browser.browser_open(f"{tools.url}/", WL, session_id="c")).output
    await browser.browser_act("click", element_index=_index_of(read, "Go two"), session_id="c", whitelist=WL)
    after = await browser.browser_read(session_id="c", full=True, whitelist=WL)
    assert "Page Two" in after.output and "Title: 'Two'" in after.output
    unchanged = await browser.browser_read(session_id="c", whitelist=WL)
    assert "no visible change" in unchanged.output  # a diffed read doesn't resend the page


async def test_reopen_same_url_returns_diff_not_full_page(tools):
    url = f"{tools.url}/"
    first = await browser.browser_open(url, WL, session_id="c")
    again = await browser.browser_open(url, WL, session_id="c")
    assert "Interactive elements" in first.output
    assert "page change since last look" in again.output and "Interactive elements" not in again.output


async def test_sessions_are_isolated_per_chat_and_closable(tools):
    await browser.browser_open(f"{tools.url}/", WL, session_id="a")
    read_b = (await browser.browser_open(f"{tools.url}/", WL, session_id="b")).output
    await browser.browser_act("click", element_index=_index_of(read_b, "Click me"), session_id="b")
    assert "nothing yet" in (await browser.browser_read(session_id="a", full=True)).output
    assert (await browser.browser_close(session_id="a")).success
    assert not (await browser.browser_act("click", target="button", session_id="a")).success
    assert (await browser.browser_act("click", target="button", session_id="b")).success


async def test_act_without_target_and_without_session(tools):
    assert not (await browser.browser_act("click", element_index=0, session_id="none")).success
    await browser.browser_open(f"{tools.url}/", WL, session_id="c")
    res = await browser.browser_act("click", session_id="c")
    assert not res.success and "element_index" in res.error


# ---- whitelist enforcement: the LLM can never reach a site that isn't whitelisted -----

async def test_open_of_unlisted_site_is_refused(tools):
    res = await browser.browser_open("http://evil.example/", WL, session_id="c")
    assert not res.success and "not in whitelist" in res.error
    assert not tools.hits


async def _open_links(tools, whitelist=WL):
    read = (await browser.browser_open(f"{tools.url}/links.html", whitelist, session_id="c")).output
    return read


async def _assert_stayed_on_allowed_site(session_id="c"):
    sess = browser._sessions[session_id]
    assert sess["page"].url.startswith("http://127.0.0.1"), sess["page"].url
    assert len(sess["context"].pages) == 1  # no popup or new tab was opened
    for page in sess["context"].pages:
        assert not page.url.startswith("http://localhost"), page.url


@pytest.mark.parametrize("label", ["External link", "JS nav", "Popup", "Submit form", "File link"])
async def test_every_way_of_leaving_the_whitelist_is_blocked(tools, label):
    read = await _open_links(tools)
    res = await browser.browser_act("click", element_index=_index_of(read, label), session_id="c", whitelist=WL)
    assert res.success  # the click itself worked; the navigation it triggered did not
    if label in ("External link", "JS nav", "Submit form"):
        assert "Blocked — not whitelisted: localhost" in res.output
    await asyncio.sleep(0.5)  # give any (wrongly) opened popup time to show up before checking
    await _assert_stayed_on_allowed_site()
    assert not tools.reached("localhost", "/two.html")


async def test_same_navigations_work_when_the_site_is_whitelisted(tools):
    """Positive control: it's the whitelist, not a broken page, that stopped the clicks above."""
    read = await _open_links(tools, BOTH)
    res = await browser.browser_act("click", element_index=_index_of(read, "External link"), session_id="c", whitelist=BOTH)
    assert res.success and "Blocked" not in res.output
    assert browser._sessions["c"].get("page").url.startswith("http://localhost")
    assert tools.reached("localhost", "/two.html")


async def test_redirect_to_unlisted_site_is_blocked_at_the_hop(tools):
    read = await _open_links(tools)
    res = await browser.browser_act("click", element_index=_index_of(read, "Redirecting link"), session_id="c", whitelist=WL)
    assert "Blocked — not whitelisted: localhost" in res.output
    assert tools.reached("127.0.0.1", "/redirect") and not tools.reached("localhost", "/two.html")
    await _assert_stayed_on_allowed_site()


async def test_open_that_redirects_to_unlisted_site_fails_cleanly(tools):
    res = await browser.browser_open(f"{tools.url}/redirect", WL, session_id="c")
    assert not res.success and "Blocked — not whitelisted: localhost" in res.error
    assert not tools.reached("localhost", "/two.html")
    ok = await browser.browser_open(f"{tools.url}/redirect", BOTH, session_id="c2")
    assert ok.success and "Page Two" in ok.output


async def test_removing_a_site_mid_session_closes_the_page(tools):
    await _open_links(tools)
    res = await browser.browser_read(session_id="c", whitelist=[])
    assert not res.success and "no longer whitelisted" in res.error
    assert browser._sessions["c"]["page"].url == "about:blank"

    await browser.browser_open(f"{tools.url}/links.html", WL, session_id="d")
    res = await browser.browser_act("click", target="a", session_id="d", whitelist=[])
    assert not res.success and "no longer whitelisted" in res.error


async def test_adding_a_site_mid_session_takes_effect_immediately(tools):
    read = await _open_links(tools)
    idx = _index_of(read, "External link")
    blocked = await browser.browser_act("click", element_index=idx, session_id="c", whitelist=WL)
    assert "Blocked" in blocked.output
    allowed = await browser.browser_act("click", element_index=idx, session_id="c", whitelist=BOTH)
    assert "Blocked" not in allowed.output and browser._sessions["c"]["page"].url.startswith("http://localhost")


async def test_an_entry_with_a_path_whitelists_the_whole_site_but_not_other_sites(tools):
    entry = [f"{tools.url}/links.html"]  # like https://app.example.com/portal/home
    start = await browser.browser_open(f"{tools.url}/links.html", entry, session_id="c")
    assert start.success
    # anywhere else on the same site is fine, including paths outside the entry's
    other_page = await browser.browser_open(f"{tools.url}/two.html", entry, session_id="c")
    assert other_page.success and "Page Two" in other_page.output
    read = (await browser.browser_open(f"{tools.url}/links.html", entry, session_id="c")).output
    res = await browser.browser_act("click", element_index=_index_of(read, "Same site link"), session_id="c", whitelist=entry)
    assert "Blocked" not in res.output and browser._sessions["c"]["page"].url.endswith("/two.html")
    # ...but the guard still stops navigation to a different site
    await browser.browser_open(f"{tools.url}/links.html", entry, session_id="c")
    res = await browser.browser_act("click", element_index=_index_of(read, "External link"), session_id="c", whitelist=entry)
    assert "Blocked — not whitelisted: localhost" in res.output
    assert not tools.reached("localhost", "/two.html")


async def test_page_initiated_subresources_still_load(tools):
    await _open_links(tools)
    for _ in range(30):  # the image loads after DOMContentLoaded
        if tools.reached("localhost", "/pixel.png"):
            break
        await asyncio.sleep(0.1)
    assert tools.reached("localhost", "/pixel.png")  # an image on another host: the page's doing, not the model's


async def test_redirect_chain_is_checked_at_every_hop(tools):
    """A whitelisted site that redirects onward (open redirect) can't be used to reach an unlisted one."""
    res = await browser.browser_open(f"{tools.url}/redirect?via=1", WL, session_id="c")
    assert not res.success and not tools.reached("localhost", "/two.html")


async def test_guard_still_applies_after_an_allowed_cross_site_navigation(tools):
    read = await _open_links(tools, BOTH)
    await browser.browser_act("click", element_index=_index_of(read, "External link"), session_id="c", whitelist=BOTH)
    assert browser._sessions["c"]["page"].url.startswith("http://localhost")
    tools.hits.clear()
    # now on localhost with only localhost whitelisted: the way back to 127.0.0.1 must be blocked
    res = await browser.browser_act("click", target="a", session_id="c", whitelist=["localhost"])
    assert "Blocked — not whitelisted: 127.0.0.1" in res.output
    assert browser._sessions["c"]["page"].url.startswith("http://localhost")
    assert not tools.reached("127.0.0.1", "/links.html")


async def test_executor_injects_the_live_whitelist_and_ignores_a_model_supplied_one(tools, monkeypatch, tmp_path):
    from app.agents import executor as executor_mod

    async def live_whitelist(db, user_id, kind="browser"):
        return ["127.0.0.1"] if kind == "browser" else []

    monkeypatch.setattr(executor_mod, "load_whitelist_patterns", live_whitelist)
    ex = executor_mod.Executor(str(tmp_path))
    usage = executor_mod.LLMResponse(content="", prompt_tokens=0, completion_tokens=0)
    replies = iter([
        # the model tries to smuggle in its own whitelist and session id
        ({"tool_calls": [{"tool": "browser_open", "arguments": {
            "url": f"http://localhost:{tools.port}/", "whitelist": ["localhost"], "session_id": "other"}}], "done": False, "result": ""}, usage),
        ({"tool_calls": [{"tool": "browser_open", "arguments": {"url": f"{tools.url}/"}}], "done": False, "result": ""}, usage),
        ({"tool_calls": [], "done": True, "result": "finished"}, usage),
    ])

    async def fake_complete_json(*a, **k):
        return next(replies)

    monkeypatch.setattr(ex.llm, "complete_json", fake_complete_json)
    outcome = await ex.execute_task("t", "c", {}, None, run_context={"user_id": "u", "chat_id": "real-chat"}, db=object())
    first, second = outcome.tool_log
    assert not first["success"] and "not in whitelist" in first["output"]
    assert second["success"] and "real-chat" in browser._sessions and "other" not in browser._sessions
    assert not tools.reached("localhost", "/")


# ---- token trimming -------------------------------------------------------

def test_compact_text_drops_lines_that_are_only_element_labels():
    text = "Welcome\n\n\nHome  Products   Pricing\n\nItem  Price\nWidget 1\t$1.99  Buy widget 1\nBuyer protection\n"
    out = browser._compact_text(text, ["Home", "Products", "Pricing", "Buy widget 1", "Buy"])
    assert out == "Welcome\n\nItem Price\nWidget 1 $1.99 Buy widget 1\nBuyer protection"


async def test_snapshot_is_compact(tools):
    res = await browser.browser_open(f"{tools.url}/", WL, session_id="c")
    out = res.output
    assert "<option>" not in out                      # options are folded into their <select>
    assert "call browser_act with element_index" not in out  # no per-snapshot usage footer
    assert "\n\n\n" not in out and "   " not in out
    visible = out.split("Visible text:")[1].split("Interactive elements:")[0]
    assert "Fake button div" not in visible and "Go two" not in visible  # already listed as elements
    assert "Hello SOMA" in visible and "nothing yet" in visible          # real content is kept



def test_a_diff_bigger_than_the_page_returns_the_page():
    old = "\n".join(f"old line {i}" for i in range(50))
    new = "\n".join(f"new line {i}" for i in range(50))
    out = browser._diff_snapshots(old, new)
    assert out.startswith("(most of the page changed") and out.endswith(new)
    small = browser._diff_snapshots(old, old.replace("old line 7", "changed"))
    assert "+changed" in small and "(most of the page" not in small


def test_compact_text_drops_label_only_lines_and_keeps_the_rest():
    text = "Home | About | Contact\nPrice is 5 Home\n\n\nFooter"
    out = browser._compact_text(text, ["Home", "About", "Contact", "Footer"])
    assert out == "Price is 5 Home"

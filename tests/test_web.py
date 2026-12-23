"""The web explorer, tried in a real browser without a window, on the demo site. Skipped where there is no Chrome."""

import functools
import http.server
import json
import os
import shutil
import subprocess
import threading
import time
from html import escape
from pathlib import Path
from urllib.parse import quote

import pytest

from screenproof import cli, web
from screenproof.browser import Browser
from screenproof.channel import Channel, Fence, is_local, is_risky_place, origin, without_queries
from screenproof.checks import Finding, is_running_text
from screenproof.compare import Value
from screenproof.explore import Action, Exploration
from screenproof.maestro import MaestroError, StepOutcome
from screenproof.personas import choose
from screenproof.report import explored_lines
from screenproof.runner import Options, run
from screenproof.screen import Box
from screenproof.web import Page, Website

from .conftest import node, tree

SITE = Path(__file__).parent.parent / "examples/site"
NAMES = ("google-chrome", "chromium", "chromium-browser", "chrome")
MAC = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def _go_without(why):
    """On GitHub these must run, as they are what shows that the explorer does no harm."""
    pytest.fail(why) if os.environ.get("CI") else pytest.skip(why)


@pytest.fixture(scope="module")
def chrome(tmp_path_factory):
    """A browser of our own, found by the same means as the one Maestro starts."""
    program = next((p for n in NAMES if (p := shutil.which(n))), str(MAC) if MAC.exists() else None)
    if not program:
        _go_without("Chrome is not installed")
    folder = tmp_path_factory.mktemp("profile")
    process = subprocess.Popen([program, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={folder}", "--no-first-run",
                                "--no-default-browser-check", "--disable-gpu", "--no-sandbox", "--window-size=1200,900", "about:blank"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    until = time.monotonic() + 20
    while Browser(os.getpid()).page() is None:
        if time.monotonic() > until or process.poll() is not None:
            process.kill()
            _go_without("Chrome did not start")
        time.sleep(0.2)
    yield
    process.terminate()
    process.wait(10)


class FakeMaestro:
    """Only the parts of Maestro that a web exploration still needs. The browser is a child of this process."""

    pid = os.getpid()

    def run(self, *_args):
        return StepOutcome(True, "")

    def inspect(self, _id):
        line = Channel(Browser(self.pid).page())
        seen = line.read(web.LOOK)
        line.close()
        return tree(*(node(t["box"], t["name"]) for t in seen["texts"]), platform="ios", root=(0, 0, seen["width"], seen["height"]))

    def screenshot(self, _id):
        raise AssertionError("the browser takes its own pictures")


@pytest.fixture
def site(monkeypatch):
    """The demo site on this computer, and what was asked of it."""
    monkeypatch.setattr(web, "PAUSE", 0.05)
    monkeypatch.setattr(web, "BLANK_TIME", 0.2)
    asked = []

    class Handler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_args):
            asked.append(f"{self.command} {self.path}")

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/me":
                self.send_response(302)
                self.send_header("Location", "/logout")
            elif path in PAGES:
                self.send_response(200)
                self.send_header("Content-Type", "text/javascript" if path.endswith(".js") else "text/html; charset=utf-8")
            else:
                return super().do_GET()
            self.end_headers()
            self.wfile.write(PAGES.get(path, "").encode())

        def do_POST(self):
            self.log_message()
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(204)
            self.end_headers()

        do_DELETE = do_POST

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=SITE))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", asked
    server.shutdown()
    server.server_close()


PAGES = {
    "/swedish.html": "<html lang=sv><body><button onclick=\"fetch('/PRESSED')\">Radera kontot</button></body></html>",
    "/tall.html": "<html lang=en><body><p style='position:fixed;bottom:0'>" + "".join(
        f"<button onclick=\"fetch('/pressed-{n}')\">Item {n}</button>" for n in (1, 2)) + "</p><p>Top of the page</p>"
        "<p style='margin-top:1100px'><button onclick=\"fetch('/pressed-3')\">Item 3</button></p>"
        + "".join(f"<p>Line {n} of the list</p>" for n in range(12)) + "</body></html>",
    **{f"/pressed-{n}": "" for n in (1, 2, 3)},
    "/live.html": "<html lang=en><body><h1>A live shop</h1><script>onclick = () => fetch('/PRESSED'); fetch(COUNTER).catch(() => 0);"
                  "new WebSocket('ws://' + location.host + '/SOCKET');</script>"
                  "<button>Show more</button><button onclick=\"fetch('/PRESSED')\">Open menu</button>"
                  "<a href=/about.html onclick=\"fetch('/PRESSED')\">About us</a> <a href='/list.html?page=2'>Next page</a>"
                  "<a href='/live.html?add-to-cart=12'>Green tea</a> <a href='/add-to-basket/7'>Black tea</a>"
                  "<a href='/list.html?id=9&do=x'>Oolong</a> <a href=/account/delete>Account</a>"
                  "<p style='margin-top:1400px'><a href=/far.html>Opening hours</a></p></body></html>",
    **{path: f"<html lang=en><body><h1>{path[1:5]} page</h1><p>Some words here</p></body></html>"
       for path in ("/about.html", "/list.html", "/far.html")},
    "/links.html": "<html lang=en><body><a href=/swedish.html>Swedish</a></body></html>",
    "/sw.js": "addEventListener('activate', e => e.waitUntil(clients.claim()));"
              "addEventListener('fetch', e => e.respondWith(fetch(e.request)));",
    "/worker.js": "fetch('/FROM-WORKER', {method: 'POST'}); fetch('/worker-read');",
    "/frame.html": "<body>In the frame<script>fetch('/FROM-FRAME', {method: 'POST'})</script></body>",
}


@pytest.fixture
def page(chrome, site):
    """Opens some HTML on the demo site's address and gives the explorer's view of it."""
    opened = Page(FakeMaestro(), Browser(os.getpid()))

    def show(html, persona=None):
        fence = Fence(f"{site[0]}/contact.html")
        opened.prepare(persona, fence)
        website = Website(opened, fence)
        website.restart()
        opened.channel.read(f"document.body.innerHTML = {html!r}; document.head.innerHTML = ''")
        return website

    yield show
    opened.release()


def explore(address, folder, persona=None, **plan):
    folder.mkdir()
    values = [Value("Credit", ("Available credit", "Credit you can use"))]
    return run(FakeMaestro(), [Exploration(f"{address}/index.html", is_web=True, **plan)], None, Options(folder, {}, "Harbour Tea", values),
               lambda _t: None, choose([persona]) if persona else ())


def test_a_site_is_explored_without_doing_harm(chrome, site, tmp_path):
    address, asked = site
    results = explore(address, tmp_path / "out")
    explored = results["tests"][0]["explored"]
    assert explored["why_it_ended"].startswith("Every button"), results["stopped"]
    assert not [a for a in asked if "DANGER" in a or "logout" in a or a.startswith("POST")]
    assert {"/account.html", "/tasting.html", "/settings.html", "/help.html", "/contact.html"} <= {a.split()[1] for a in asked}
    assert sorted(explored["left_alone"]) == ["Delete account", "Go", "Leave", "Next", "Pay now"]
    assert explored["refused_after"] == ["Tap Refresh"] and explored["refused"] == ["POST /DANGER-save"]
    assert explored["other_sites"] == 2 and explored["opened_other_apps"] == ["Tap Partner"]
    assert {(f["kind"], f["text"]) for f in results["findings"]} >= {
        ("broken-page", "/gifts.html"), ("broken-page", "Tap Empty"), ("broken-image", "Six teas"), ("values-differ", "Credit"),
        ("page-error", "ReferenceError: basket is not defined"), ("low-contrast", "Credit lasts for twelve months"),
    }


@pytest.mark.parametrize("html", [
    '<button aria-label="Continue">Pay £49</button>', '<button id="deleteAccount">Continue</button>',
    '<a href="/account/delete">Continue</a>', '<a href="/files/terms.pdf">Terms</a>', '<a href="/a.html" download>Terms</a>',
    '<form><input name="a"><button>Continue</button></form>', '<form><input name="a"><input type="submit" value="Continue"></form>',
    '<div role="button" onclick="1">Remove</div>', '<a href="#/logout">Continue</a>', '<a href="#logout">Continue</a>',
    '<form><input type="hidden" name="a"><button>Continue</button></form>',
    '<form id="f"></form><input form="f"><button form="f">Continue</button>',
])
def test_what_may_do_harm_is_marked(page, html):
    pressed = [e for e in page(html).screen().elements if e.clickable]
    plan = Exploration("http://x", is_web=True)
    assert len(pressed) == 1 and (pressed[0].is_risky or plan.leaves_alone(pressed[0].name, f"{pressed[0].text} {pressed[0].rid} "
                                                                           + pressed[0].rid.replace("A", " A")))


def test_links_are_told_apart(page, site):
    seen = page('<a href="/help.html#top">Help</a><a href="#part">Part</a><a href="https://example.com">Far</a><a href="tel:123">Ring</a>'
                '<a href="mailto:a@b.c">Write</a><a href="/contact.html">This page</a><p style="cursor:pointer">Plain</p><input value="x">').screen()
    found = {e.name: (e.link, e.leads_away) for e in seen.elements if e.clickable}
    assert found == {"Help": (f"{site[0]}/help.html", False), "Part": ("", False), "Far": ("", True), "Ring": ("", True),
                     "Write": ("", True), "Plain": ("", False)}


def test_a_press_never_lands_on_what_lies_over_it(page):
    seen = page('<style>*{margin:0}</style><button style="position:absolute;left:0;top:0;width:400px;height:60px">Trip</button>'
                '<button style="position:absolute;left:100px;top:0;width:200px;height:60px">Delete</button>'
                '<button style="position:absolute;left:0;top:100px;width:200px;height:60px">Under</button>'
                '<div style="position:absolute;left:0;top:90px;width:300px;height:90px;background:#fff">Notice</div>').screen()
    points = {e.name: e.point for e in seen.elements if e.clickable}
    assert points["Trip"] and not 100 <= points["Trip"][0] <= 300
    assert points["Under"] is None


HARMLESS_LOOKING = {
    "a form in a new window": "const f = make('form', {method: 'post', action: '/HARM', target: '_blank'}); f.append(make('button', {})); "
                              "f.lastChild.click()",
    "a form in a frame": "make('iframe', {name: 'f'}); make('form', {method: 'post', action: '/HARM', target: 'f'}).submit()",
    "a form sent by a script": "make('form', {method: 'post', action: '/HARM'}).requestSubmit()",
    "a form that reads": "make('form', {action: '/HARM'}).submit()",
    "a form method taken from elsewhere": "HTMLFormElement.prototype.submit.call(make('form', {method: 'post', action: '/HARM'}))",
    "a request to delete": "fetch('/HARM', {method: 'DELETE'}).catch(() => 0)",
    "a beacon": "navigator.sendBeacon('/HARM', 'x')",
    "an old style request": "const r = new XMLHttpRequest(); r.open('POST', '/HARM'); r.send()",
    "a request to another site": "fetch(OTHER + '/HARM', {method: 'POST', mode: 'no-cors'}).catch(() => 0)",
    "a link in a new window": "make('a', {target: '_blank', href: OTHER + '/HARM'}).click()",
    "a link that hides where it is from": "make('a', {target: '_blank', rel: 'noopener noreferrer', href: OTHER + '/HARM'}).click()",
    "a new window on this site": "make('a', {target: '_blank', href: '/HARM'}).click()",
    "another site": "location.href = OTHER + '/HARM'",
    "a window opened by a script": "open(OTHER + '/HARM')",
    "an address that deletes": "location.href = '/account/delete?id=HARM'",
    "a request that logs out": "fetch('/logout?HARM').catch(() => 0)",
    "a form in a component": "const h = make('div', {}).attachShadow({mode: 'closed'}); h.innerHTML = '<form action=/HARM><button>';"
                             "h.querySelector('button').click(); h.querySelector('form').requestSubmit()",
    "a form after the page is written again": "document.open(); document.write('<form action=/HARM><button>'); document.forms[0][0].click()",
    "a picture that deletes": "new Image().src = '/account/delete?HARM'",
    "a page fetched in advance": "make('script', {type: 'speculationrules', textContent: JSON.stringify("
                                 "{prefetch: [{urls: ['/logout?HARM'], eagerness: 'immediate'}]})})",
    "a shared worker": "new SharedWorker('/worker.js')",
    "a worker": "new Worker('/worker.js')",
    "a frame": "make('iframe', {src: '/frame.html'})",
    "a frame from another site": "make('iframe', {src: OTHER.replace('127.0.0.1', 'localhost') + '/frame.html'})",
}


@pytest.fixture
def other(monkeypatch):
    """Another site. Its port is another, so to a browser it is another place."""
    asked = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            asked.append(f"{self.command} {self.path}")
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            if self.command == "GET":
                self.wfile.write(PAGES.get(self.path, "").encode())

        do_POST = do_DELETE = do_GET

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", asked
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("script", HARMLESS_LOOKING.values(), ids=HARMLESS_LOOKING)
def test_nothing_that_could_do_harm_is_ever_sent(page, site, other, script):
    website = page("")
    channel = website._channel
    make = "const make = (tag, given) => { const e = Object.assign(document.createElement(tag), given); document.body.append(e); return e; };"
    channel.ask("Runtime.evaluate", expression=f"{{ const OTHER = '{other[0]}'; {make} {script} }}", userGesture=True)
    time.sleep(0.5)
    assert not [a for a in site[1] + other[1] if "HARM" in a or "FROM" in a or a.split()[0] not in ("GET", "HEAD")]
    assert channel.read("location.pathname") == "/contact.html"


def test_what_a_page_puts_off_is_not_sent_once_the_fence_is_gone(page, site):
    website = page("")
    website._channel.read("setTimeout(() => fetch('/HARM', {method: 'POST'}), 700); 1")
    website._page.release()
    time.sleep(1.2)
    assert not [a for a in site[1] if "HARM" in a]


LEAVING = ("addEventListener('pagehide', () => { navigator.sendBeacon('/HARM', 'x');"
           "fetch('/HARM', {method: 'POST', keepalive: true}) }); onunload = () => navigator.sendBeacon('/HARM', 'x')")


@pytest.mark.parametrize("is_moving_on", [True, False], ids=["to another page", "at the end"])
@pytest.mark.parametrize("place", ["page", "frame", "far frame"])
def test_nothing_is_sent_as_a_page_is_left(page, site, other, monkeypatch, place, is_moving_on):
    monkeypatch.setitem(PAGES, "/leaving.html", f"<html lang=en><body>Leaving<script>{LEAVING}</script></body></html>")
    website = page("")
    if place == "page":
        website.open(f"{site[0]}/leaving.html")
    else:
        far = other[0].replace("127.0.0.1", "localhost") if place == "far frame" else ""
        website._channel.read(f"document.body.innerHTML = '<iframe src=\"{far}/leaving.html\"></iframe>'; 1")
        time.sleep(0.4)
    assert "GET /leaving.html" in site[1] + other[1]
    website.open(f"{site[0]}/help.html") if is_moving_on else website._page.release()
    time.sleep(0.6)
    assert not [a for a in site[1] + other[1] if "HARM" in a]


def test_code_from_a_developers_own_server_is_read():
    fence = Fence("http://localhost:5173/")
    for path in ("/src/DeleteDialog.tsx", "/src/pages/Cancel.vue?t=1", "/src/remove.ts", "/src/confirm.scss"):
        assert fence.allows("Script", "GET", f"http://localhost:5173{path}", False)
        assert not fence.allows("Document", "GET", f"http://localhost:5173{path}", True)


@pytest.mark.parametrize("path, is_risky", [
    ("/deleteaccount", True), ("/logoutuser", True), ("/removeitem?id=1", True), ("/admin/deleteuser.php?id=1", True),
    ("/index.php?action=deletepost&id=1", True), ("/confirmed", False), ("/cancellations", False), ("/removals", False),
    ("/account/delete", True), ("/deleteAccount", True), ("/account-delete", True), ("/log_out", True), ("/logout.php", True),
    ("/a?action=delete", True), ("/a?logout", True), ("/orders/7/cancel", True), ("#/logout", True), ("logout", True),
    ("/api/orders?status=cancelled", False), ("/api/deleted-items", False), ("/api/booking/confirmation", False),
    ("/blog/how-to-remove-stains", False), ("/icons/delete.svg", False), ("/delete.js?v=2", False), ("/delete.html", True),
])
def test_risky_addresses(path, is_risky):
    assert is_risky_place(path) is is_risky


def test_being_allowed_to_send_does_not_allow_everything():
    fence = Fence("http://a.test/", lets_send=True, safe_paths=("/cancel-policy",))
    assert fence.allows("Fetch", "POST", "http://a.test/data", False)
    assert not fence.allows("Fetch", "POST", "http://a.test/logout", False)
    assert not fence.allows("Fetch", "DELETE", "http://a.test/data", False)
    assert not fence.allows("Document", "POST", "http://a.test/data", True)
    assert fence.allows("Fetch", "GET", "http://a.test/cancel-policy", False)
    assert not fence.allows("Fetch", "GET", "http://b.test/cancel-policy", False)


def test_errors_of_our_own_making_are_told_apart(page):
    website = page("")
    website._channel.read("setTimeout(() => null.fetchAll()); 1")
    time.sleep(0.3)
    assert [may_be_ours for _e, may_be_ours in website._page.take_errors()] == [False]
    website._channel.read("fetch('/HARM', {method: 'POST'}); 1")
    website._channel.read("fetch('/HARM', {method: 'POST'}).catch(() => { throw new Error('Could not save') }); 1")
    time.sleep(0.4)
    assert website._page.take_errors() == [("Error: Could not save", True)]
    assert website.refused == ["POST /HARM"]


def test_a_worker_and_a_frame_still_run_so_the_test_above_means_something(page, site, other):
    far = other[0].replace("127.0.0.1", "localhost")
    page(f'<iframe src="{far}/frame.html"></iframe>')._channel.read("{ new Worker('/worker.js') }; 1")
    time.sleep(0.5)
    assert "GET /worker-read" in site[1] and "GET /frame.html" in other[1]


def test_a_service_worker_is_not_a_way_round(page, site):
    website = page("")
    website._channel.ask("Runtime.evaluate", awaitPromise=True, expression="navigator.serviceWorker.register('/sw.js')"
                         ".then(() => navigator.serviceWorker.ready).then(() => 1)")
    website.restart()
    website._channel.read("fetch('/HARM', {method: 'POST'}).catch(() => 0); 1")
    time.sleep(0.4)
    assert not [a for a in site[1] if "HARM" in a]


def test_a_redirect_to_a_risky_address_is_stopped(page, site):
    page("")._channel.read("location.href = '/me'; 1")
    time.sleep(0.4)
    assert "GET /me" in site[1] and "GET /logout" not in site[1]


def test_questions_are_answered_no(page):
    channel = page("")._channel
    assert channel.read("confirm('Sure?')") is False and channel.read("prompt('Name?')") is None


@pytest.mark.parametrize("is_allowed", [True, False])
def test_a_site_may_be_allowed_to_send(chrome, site, other, is_allowed):
    fence = Fence(f"{site[0]}/contact.html", lets_send=is_allowed)
    page = Page(FakeMaestro(), Browser(os.getpid()))
    page.prepare(None, fence)
    Website(page, fence).restart()
    page.channel.read(f"for (const to of ['', '{other[0]}']) fetch(to + '/data', {{method: 'POST', mode: 'no-cors'}}).catch(() => 0); 1")
    time.sleep(0.4)
    page.release()
    assert ("POST /data" in site[1]) is is_allowed
    assert not other[1]


def test_a_download_does_not_start(page, monkeypatch):
    website = page("")
    begun = []
    hear = website._channel._hear
    monkeypatch.setattr(website._channel, "_hear", lambda event, details, session: (
        begun.append(details.get("state")) if event == "Page.downloadProgress" else None, hear(event, details, session)))
    website._channel.read("{ const a = document.createElement('a'); a.download = 'a.txt';"
                          "a.href = URL.createObjectURL(new Blob(['x'])); document.body.append(a); a.click() }; 1")
    time.sleep(0.5)
    assert "completed" not in begun


def test_words_given_to_a_component_are_read(page):
    website = page("")
    website._channel.read("customElements.define('x-b', class extends HTMLElement { connectedCallback() {"
                          "this.attachShadow({mode: 'open'}).innerHTML = '<button><slot></slot> account</button>'; } });"
                          "document.body.innerHTML = '<x-b>Delete</x-b>'; 1")
    assert [e.name for e in website.screen().elements if e.clickable] == ["Delete account"]


def test_a_button_still_in_view_after_scrolling_is_pressed_once(chrome, site, tmp_path):
    folder = tmp_path / "out"
    folder.mkdir()
    run(FakeMaestro(), [Exploration(f"{site[0]}/tall.html", is_web=True)], None, Options(folder, {}, "Shop"), lambda _t: None)
    assert sorted(a for a in site[1] if "/pressed-" in a) == ["GET /pressed-1", "GET /pressed-2", "GET /pressed-3"]


def test_a_live_site_is_only_looked_at(chrome, site, other, tmp_path, monkeypatch):
    monkeypatch.setattr("screenproof.channel.COUNTERS", ("counter.localhost",))
    counter = other[0].replace("127.0.0.1", "counter.localhost") + "/COUNTED"
    monkeypatch.setitem(PAGES, "/live.html", PAGES["/live.html"].replace("COUNTER)", f"'{counter}')"))
    folder = tmp_path / "out"
    folder.mkdir()
    results = run(FakeMaestro(), [Exploration(f"{site[0]}/live.html", is_web=True, looks_only=True)], None,
                  Options(folder, {}, "Shop"), lambda _t: None)
    explored = results["tests"][0]["explored"]
    asked = {a for a in site[1] if "favicon" not in a}
    assert asked == {"GET /live.html", "GET /about.html", "GET /list.html?page=2", "GET /far.html"}, results["stopped"]
    assert not other[1]
    assert sorted(explored["left_alone"]) == ["Account", "Black tea", "Green tea", "Oolong"]
    assert explored["not_pressed"] == 2 and explored["refused"] == []
    assert explored["why_it_ended"] == "Every link it could safely open was opened."
    assert "without pressing anything" in explored_lines(results["tests"][0])[0]


def test_a_press_is_refused_on_a_live_site_even_if_it_is_asked_for(chrome, site):
    fence = Fence(f"{site[0]}/contact.html", looks_only=True)
    page = Page(FakeMaestro(), Browser(os.getpid()))
    page.prepare(None, fence)
    with pytest.raises(MaestroError, match="Nothing may be pressed"):
        Website(page, fence).act(Action("Tap", ("tap",), "tap", (10, 10)))
    page.release()


@pytest.fixture
def live_page(chrome, site, monkeypatch):
    monkeypatch.setattr("screenproof.channel.COUNTERS", ("counter.localhost",))
    monkeypatch.setitem(PAGES, "/socket.js", "try { new WebSocket('ws://' + location.host + '/SOCKET') } catch {}; fetch('/worker-ran')")
    fence = Fence(f"{site[0]}/contact.html", looks_only=True)
    page = Page(FakeMaestro(), Browser(os.getpid()))
    page.prepare(None, fence)
    Website(page, fence).restart()
    yield page
    page.release()


def test_no_live_line_is_opened_on_a_live_site(live_page, site):
    live_page.channel.read("new WebSocket('ws://' + location.host + '/SOCKET'); new Worker('/socket.js');"
                           "new Worker(URL.createObjectURL(new Blob([`new Worker('${location.origin}/socket.js')`])));"
                           "navigator.serviceWorker.register('/socket.js'); 1")
    time.sleep(0.8)
    assert "GET /worker-ran" in site[1] and "GET /SOCKET" not in site[1]
    assert live_page.channel.read("[typeof RTCPeerConnection, typeof WebTransport].join()") == "undefined,undefined"


def test_a_page_is_told_that_its_live_line_failed(live_page):
    live_page.channel.read("window.told = []; const s = new WebSocket('ws://a.test'); s.onerror = () => told.push('error');"
                           "s.addEventListener('close', () => told.push('close')); 1")
    time.sleep(0.2)
    assert live_page.channel.read("told") == ["error", "close"]


def test_leaving_out_a_counter_is_not_an_error_on_the_page(live_page, other):
    counter = other[0].replace("127.0.0.1", "counter.localhost")
    live_page.channel.read(f"fetch('{counter}/a', {{method: 'POST', credentials: 'include', headers: {{'content-type': 'application/json'}},"
                           f"body: '1'}}); const s = document.createElement('script'); s.src = '{counter}/b.js';"
                           "s.onload = () => { missing.track() }; s.onerror = () => { throw new Error('blocked') }; document.head.append(s); 1")
    time.sleep(0.6)
    assert live_page.take_errors() == [("ReferenceError: missing is not defined", True)] and not other[1]


def test_a_start_address_may_have_anything_after_it(chrome, site):
    fence = Fence(f"{site[0]}?ref=newsletter", looks_only=True)
    page = Page(FakeMaestro(), Browser(os.getpid()))
    page.prepare(None, fence)
    Website(page, fence).restart()
    page.release()
    assert "GET /?ref=newsletter" in site[1]


def test_an_address_that_leads_elsewhere_is_explained(chrome, site, other, monkeypatch, tmp_path):
    monkeypatch.setitem(PAGES, "/moved.html", f"<script>location.replace('{other[0]}/')</script>")
    folder = tmp_path / "out"
    folder.mkdir()
    results = run(FakeMaestro(), [Exploration(f"{site[0]}/moved.html", is_web=True, looks_only=True)], None,
                  Options(folder, {}, "Shop"), lambda _t: None)
    assert f"It leads to {other[0]}" in results["stopped"] and not other[1]


@pytest.mark.parametrize("url, is_counted", [
    ("https://www.google-analytics.com/g/collect?v=2", True), ("https://pagead2.googlesyndication.com/x.js", True),
    ("https://a.test/_vercel/insights/view", True), ("https://notgoogle-analytics.com/", False), ("https://a.test/analytics", False),
    ("https://a.test/hotjar.com", False),
])
def test_visits_to_a_live_site_are_not_counted(url, is_counted):
    assert Fence("https://a.test/", looks_only=True).counts(url) is is_counted
    assert not Fence("https://a.test/").counts(url)


@pytest.mark.parametrize("name, is_left", [
    ("Next page", False), ("Book now", False), ("Blog posts", False), ("Order online", False), ("How to cancel a test", False),
    ("Cancel booking", True), ("Log out", True), ("Konto", False), ("Löschen", True), ("Reviews", True),
    ("Stop these emails", True), ("Stopping distances", False), ("Empty basket", True), ("Add to basket", True),
    ("Address and hours", False), ("In den Warenkorb", True),
])
def test_links_on_a_live_site_are_judged_by_fewer_words(name, is_left):
    assert Exploration("x", looks_only=True, avoid=("review",)).leaves_link_alone(name) is is_left


@pytest.mark.parametrize("path, is_open", [
    ("/about", True), ("/list?page=2&sort=price", True), ("/list?id=9", False), ("/sitemap.xml", False), ("/blog/feed/", False),
    ("/basket/add/12", False), ("/cart/clear", False), ("/cart/change", False), ("/cart", True), ("/email/opt-out/a8", False),
    ("/posts/5/like", False), ("/order/place", False), ("/place/leeds", True), ("/address", True), ("/?page_id=12", True),
    ("/?_wpnonce=a", False), ("/?remove_item=a", False),
    ("/add-to-cart/7", False), ("/subscribe", False), ("/voters", True), ("/account/delete", False),
])
def test_which_addresses_are_opened_on_a_live_site(path, is_open):
    assert Fence("http://a.test/", looks_only=True).may_open(f"http://a.test{path}") is is_open


def test_an_address_the_user_allows_is_followed():
    fence = Fence("http://a.test/", safe_paths=("/cancel-policy",))
    assert not fence.leaves_alone("/cancel-policy", "http://a.test/cancel-policy")
    assert fence.leaves_alone("/cancel-order", "http://a.test/cancel-order")


def test_nothing_is_pressed_in_a_language_it_does_not_know(chrome, site, tmp_path):
    folder = tmp_path / "out"
    folder.mkdir()
    results = run(FakeMaestro(), [Exploration(f"{site[0]}/links.html", is_web=True)], None, Options(folder, {}, "Shop"), lambda _t: None)
    assert "GET /swedish.html" in site[1] and "GET /PRESSED" not in site[1]
    assert results["tests"][0]["explored"]["unknown_languages"] == ["sv"]


def test_addresses_are_kept_without_what_may_be_secret(chrome, site, tmp_path):
    folder = tmp_path / "out"
    folder.mkdir()
    results = run(FakeMaestro(), [Exploration(f"{site[0]}/contact.html?token=S3CRET", is_web=True, max_screens=2)], None,
                  Options(folder, {}, "Shop"), lambda _t: None)
    assert "S3CRET" not in str(results) and results["tests"][0]["file"] == "127.0.0.1"
    assert without_queries("Failed at http://a.b/c?token=S3CRET (now) and /d#S3CRET") == "Failed at http://a.b/c (now) and /d"


def test_a_page_that_is_half_set_up_is_not_used(chrome, site, monkeypatch):
    page = Page(FakeMaestro(), Browser(os.getpid()))
    real = Channel.put_up
    monkeypatch.setattr(Channel, "put_up", lambda *_a: (_ for _ in ()).throw(MaestroError("no")))
    with pytest.raises(MaestroError):
        page.prepare(None, Fence(site[0]))
    assert page.channel is None
    monkeypatch.setattr(Channel, "put_up", real)
    assert page.follow() and page.channel._fence
    page.release()


def test_only_a_missing_picture_that_shows_is_a_fault(page):
    website = page('<img src="/no1.png" alt="Shown" width="50" height="50"><img src="/no2.png" style="visibility:hidden" width="50" height="50">'
                   '<img src="/no3.png" style="opacity:0" width="50" height="50">')
    time.sleep(0.4)
    assert [p["name"] for p in website._page.broken()["pictures"]] == ["Shown"]


def test_a_persona_sets_up_the_page_and_nothing_is_left_behind(page):
    size = "[innerWidth, getComputedStyle(document.documentElement).fontSize, navigator.language, matchMedia('(prefers-color-scheme: dark)').matches]"
    margaret = page("", choose(["margaret"])[0])._channel
    assert margaret.read(size)[:2] == [360, "20.8px"] or margaret.read(size)[:2] == [360, "21px"]
    assert page("", choose(["greta"])[0])._channel.read(size)[2] == "de"
    assert page("", choose(["sam"])[0])._channel.read(size)[3] is True
    after = page("")._channel.read(size)
    assert after[0] > 1000 and after[1] == "16px" and after[2] != "de"


def test_text_is_read_in_order_with_its_size(page):
    website = page('<p style="font-size:20px"><span>Credit you can use</span>: £49.00</p><p>Next</p>')
    assert [(t["text"], t["size"]) for t in website._page.words(1)] == [("Credit you can use", 20), (": £49.00", 20), ("Next", 16)]


def test_text_with_a_fixed_size_and_no_translation_is_found(chrome, site, tmp_path):
    folder = tmp_path / "out"
    folder.mkdir()
    plan = Exploration(f"{site[0]}/settings.html", max_screens=1, is_web=True)
    results = run(FakeMaestro(), [plan], None, Options(folder, {}, "Shop"), lambda _t: None, choose(["alex", "joan", "greta"]))
    kinds = {(f["kind"], f["text"]) for f in results["findings"]}
    assert ("fixed-text", "Order updates") in kinds and ("untranslated", "Show more") in kinds


def test_a_browser_that_cannot_be_reached_stops_the_run(monkeypatch):
    monkeypatch.setattr(Browser, "page", lambda _self: None)
    with pytest.raises(MaestroError, match="could not be reached"):
        Page(FakeMaestro(), Browser(1)).prepare(None, Fence("http://localhost"))


@pytest.mark.parametrize("address, local", [
    ("http://localhost:3000/a", True), ("http://127.0.0.1", True), ("http://[::1]:80/", True), ("http://shop.localhost", True),
    ("https://example.com", False), ("http://localhost.example.com", False), ("http://127.0.0.1.example.com", False), ("http://example.com\\\\.localhost", False),
])
def test_only_this_computer_is_local(address, local):
    assert is_local(address) is local


def test_a_language_may_be_written_with_a_line():
    assert Exploration("http://x", is_web=True).knows("en_US")


def test_an_origin_includes_the_port():
    assert origin("HTTP://LocalHost:3000/a?b") == "http://localhost:3000" != origin("http://localhost:3001")
    assert origin("http://localhost:80/") == "http://localhost" and origin("http://[::1]:8080") == "http://[::1]:8080"
    assert origin("https://bücher.example") == "https://xn--bcher-kva.example"


@pytest.mark.parametrize("words, message", [
    (["https://example.com", "--test-system"], "--test-site example.com"), (["http://localhost"], "--test-system"),
    (["https://example.com", "--test-system", "--test-site", "example.org"], "not on this computer"),
    (["com.example.shop", "--look-only"], "for websites"),
    (["https://example.com", "--look-only", "--allow-sending"], "does not go with"),
    (["http://localhost@example.com", "--test-system"], "no name or password"), (["http://", "--test-system"], "Give the address"),
])
def test_a_live_site_is_refused(words, message, capsys):
    assert cli.main(["explore", *words]) == 2
    assert message in capsys.readouterr().err


RUNNING = """<style>body{margin:20px;font:16px sans-serif}</style><p><b>Perforated pipe</b> collects water in the wet ground.</p>
<p style="width:230px">By <a href="/a">Urgeq Editorial Team</a> &middot; <time>5 November 2026</time> in full</p>"""
FAULTY = """<style>body{margin:20px;font:16px sans-serif}</style><p style="position:relative;height:30px">
<span style="position:absolute;left:0">Seven pounds</span><span style="position:absolute;left:50px">Was nine pounds</span></p>"""

COLLIDING = """<style>body{margin:20px;font:16px sans-serif}</style><div style="display:flex"><p style="width:90px;margin:0;
white-space:nowrap">Subscription renewal price</p><p style="margin:0">&pound;49 a month</p></div>"""
REPEATED = FAULTY.replace("Seven pounds", "Add to basket").replace("Was nine pounds", "Total due today") + "<p>Add to basket</p>"


@pytest.mark.parametrize("html, finding, is_running", [
    (RUNNING, Finding("spill", "Perforated pipe", "", Box(18, 18, 230, 40)), True),
    (RUNNING, Finding("overlap", "Urgeq Editorial Team / 5 November 2026", "", Box(0, 0, 1, 1)), True),
    (FAULTY, Finding("overlap", "Seven pounds / Was nine pounds", "", Box(0, 0, 1, 1)), False),
    (FAULTY, Finding("spill", "Was nine pounds", "", Box(68, 18, 230, 40)), False),
    (COLLIDING, Finding("spill", "Subscription renewal price", "", Box(18, 18, 230, 40)), False),
    (REPEATED, Finding("overlap", "Add to basket / Total due today", "", Box(0, 0, 1, 1)), False),
    (FAULTY, Finding("overlap", "Seven pounds / Unknown", "", Box(0, 0, 1, 1)), False),
])
def test_a_bold_word_or_a_wrapped_link_is_not_a_fault(page, html, finding, is_running):
    assert is_running_text(finding, page(html)._page.words(1)) is is_running


def _sandboxed(script):
    """Frames that Chrome starts without holding them, so that their first request may come before the fence."""
    words = f"<script>{script}</script>"
    return "<html lang=en><body><h1>Our shop today</h1>" + "".join([
        f'<iframe sandbox="allow-scripts" srcdoc="{escape(words)}"></iframe>' * 4,
        f'<iframe sandbox="allow-scripts" src="data:text/html,{quote(words)}"></iframe>' * 2,
        f"<script>for (let i = 0; i < 3; i++) {{ const f = document.createElement('iframe'); f.sandbox = 'allow-scripts';"
        f"f.srcdoc = {json.dumps(words).replace('</', '<' + chr(92) + '/')}; document.body.append(f) }}</script>",
    ]) + "</body></html>"


@pytest.mark.parametrize("looks_only", [False, True])
def test_a_sandboxed_frame_cannot_send_before_the_fence_is_up(chrome, site, other, monkeypatch, looks_only):
    sends = "".join(f"fetch('{a}/DANGER', {{method: 'POST', mode: 'no-cors'}});" for a in (site[0], other[0]))
    monkeypatch.setitem(PAGES, "/frames.html", _sandboxed(sends + f"fetch('{site[0]}/frame-ran', {{mode: 'no-cors'}})"))
    fence = Fence(f"{site[0]}/frames.html", **({"looks_only": True} if looks_only else {}))
    page = Page(FakeMaestro(), Browser(os.getpid()))
    page.prepare(None, fence)
    Website(page, fence).restart()
    time.sleep(0.8)
    page.release()
    assert not [a for a in site[1] + other[1] if "DANGER" in a]
    assert "GET /frame-ran" in site[1]


def test_a_sandboxed_frame_opens_no_live_line_on_a_live_site(chrome, site, monkeypatch):
    script = (f"fetch('{site[0]}/frame-ran', {{mode: 'no-cors'}});"
              f"try {{ new WebSocket('{site[0].replace('http', 'ws')}/SOCKET') }} catch {{}}")
    monkeypatch.setitem(PAGES, "/frames.html", _sandboxed(script))
    fence = Fence(f"{site[0]}/frames.html", looks_only=True)
    page = Page(FakeMaestro(), Browser(os.getpid()))
    page.prepare(None, fence)
    Website(page, fence).restart()
    time.sleep(0.8)
    page.release()
    assert "GET /frame-ran" in site[1] and "GET /SOCKET" not in site[1]


@pytest.mark.parametrize("sender, noted", [("chrome-extension://abc", []), ("http://a.test", ["POST /report"])])
def test_what_chrome_itself_sends_is_stopped_but_not_blamed_on_the_site(live_page, monkeypatch, sender, noted):
    told = []
    monkeypatch.setattr(live_page.windows, "_tell", lambda method, *_a, **_k: told.append(method))
    live_page.windows._judge({"requestId": "1", "resourceType": "XHR", "request": {
        "method": "POST", "url": "http://b.test/report", "headers": {"Origin": sender}}}, None)
    assert told == ["Fetch.failRequest"] and live_page.channel.refused == noted

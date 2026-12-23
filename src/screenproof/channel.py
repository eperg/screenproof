"""An open line to Chrome, and the fence that keeps the explorer from doing harm on a website.

The fence works inside the browser: whatever a button does, a request that could change something is stopped before
it is sent. The words on buttons are only the first defence.
"""

from __future__ import annotations

import base64
import itertools
import json
import re
import threading
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlsplit

import websocket

from .maestro import MaestroError

ANSWER_TIME = 10
READS = ("GET", "HEAD", "OPTIONS")
USUAL_PORTS = {"http": 80, "https": 443}
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
VERBS = "(?i:delete|remove|destroy|erase|log[-_]?out|sign[-_]?out|unsubscribe|cancel|confirm|deactivate)"
THINGS = "(?i:account|user|item|post|file|all|record|order|page|comment|member|customer|booking|message|data|profile)"
# A whole word at the start or end of a part of an address: /delete, /deleteAccount, /deleteaccount and /account-delete,
# but not /deleted-items, /confirmation or /how-to-remove-stains.
RISKY_PLACE = re.compile(rf"(?:^|[/?&=#!]){VERBS}(?:(?![a-z])|(?={THINGS}))|[-_.]{VERBS}(?=$|[/?&=#.])")
PICTURES_AND_CODE = re.compile(r"\.(?:m?js|css|map|png|jpe?g|gif|svg|webp|avif|ico|woff2?|ttf|otf|mp[34]|webm)$", re.I)
SOURCE_CODE = re.compile(r"\.(?:tsx?|jsx|vue|svelte|astro|s[ac]ss|less)$", re.I)  # as a developer's own server gives it
SOON = 2  # seconds after a refusal in which an error may come from it
LEAVING_TIME = 0.5
# For a live site. Visits by a robot should not be counted, and advertisers treat them as fraud.
COUNTERS = ("google-analytics.com", "googletagmanager.com", "analytics.google.com", "googlesyndication.com", "doubleclick.net",
            "googleadservices.com", "adtrafficquality.google", "connect.facebook.net", "clarity.ms", "bat.bing.com", "hotjar.com",
            "hotjar.io", "analytics.tiktok.com", "snap.licdn.com", "px.ads.linkedin.com", "plausible.io", "cdn.usefathom.com",
            "static.cloudflareinsights.com", "va.vercel-scripts.com", "segment.com", "segment.io", "mixpanel.com", "posthog.com",
            "amazon-adsystem.com", "ct.pinterest.com")
OWN_COUNTERS = re.compile(r"^/_vercel/(?:insights|speed-insights)/")  # served from the site itself
# Only these may follow a ? in a link on a live site, as others may do something, such as ?add-to-cart=12.
READING_KEYS = {"page", "paged", "p", "lang", "category", "cat", "tag", "tab", "sort", "order", "orderby", "view", "year",
                "month", "page_id", "product", "s", "q", "search", "utm_source", "utm_medium", "utm_campaign"}
NOT_PAGES = re.compile(r"(?:\.(?:xml|txt|json|rss|atom)|/feed/?)$", re.I)  # for machines to read
ADDS = re.compile(r"(?:^|[/_-])(?i:add[-_]?to[-_]?(?:cart|basket|bag|list|wishlist)|subscribe|vote|accept|approve|reject)"
                  r"(?![a-z])|/(?i:cart|basket|bag)/.|/(?i:orders?)/(?i:place)"
                  r"|/(?i:add|clear|empty|opt-?out|like|unlike|upvote|downvote|follow|unfollow|verify|activate)(?=$|[/.])")
# A live connection is not a request, so the fence cannot judge what it sends. It fails here as it would with no network.
# This runs in pages, frames and workers.
NO_LIVE_LINES = """(() => {
  const closed = class extends EventTarget {
    constructor() {
      super();
      this.readyState = 3;
      setTimeout(() => {
        for (const event of [new Event('error'), new CloseEvent('close', {code: 1006})]) {
          this['on' + event.type]?.(event);
          this.dispatchEvent(event);
        }
      });
    }
    send() {}
    close() {}
  };
  Object.assign(closed, {CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3});
  globalThis.WebSocket = closed;
  for (const name of ['WebTransport', 'WebSocketStream', 'RTCPeerConnection', 'webkitRTCPeerConnection']) {
    if (globalThis[name]) globalThis[name] = undefined;
  }
  if (!globalThis.document || location.protocol === 'about:') return;
  // Frames that the page writes itself inherit this rule, and some of them start before a script can be put in them.
  const html = document.createElement('html'), head = document.createElement('head'), rule = document.createElement('meta');
  rule.httpEquiv = 'Content-Security-Policy';
  rule.content = "connect-src http: https: data: blob:";
  if (document.documentElement) {
    document.documentElement.prepend(head);
    head.append(rule);
    head.remove();
  } else {
    document.append(html);
    html.append(head);
    head.append(rule);
    html.remove();
  }
  if (globalThis.ServiceWorkerContainer) ServiceWorkerContainer.prototype.register = () => new Promise(() => {});
})()"""
# Run in each page before its own scripts. A new window would take Maestro with it, so it is opened in this one. No form
# is ever sent, whatever its address. A shared worker and a page fetched in advance would be outside the fence.
QUIET_PAGE = """(() => {
  window.open = to => { if (to) location.href = new URL(to, location.href).href; return window; };
  window.print = () => {};
  window.SharedWorker = undefined;
  const stop = e => { e.preventDefault(); e.stopImmediatePropagation(); };
  const hush = e => e.stopImmediatePropagation();
  const stopSending = e => {
    if (e.composedPath().some(n => n.form && /^(submit|image)$/.test(n.type))) e.preventDefault();
  };
  const guard = place => {
    place.addEventListener('submit', stop, true);
    place.addEventListener('click', stopSending, true);
    // What a page does as it is left, such as saving a draft, could come too late to be stopped.
    for (const leaving of ['pagehide', 'unload', 'visibilitychange', 'freeze']) place.addEventListener(leaving, hush, true);
  };
  guard(window);
  HTMLFormElement.prototype.submit = HTMLFormElement.prototype.requestSubmit = () => {};
  const attach = Element.prototype.attachShadow;
  Element.prototype.attachShadow = function (how) { const root = attach.call(this, how); guard(root); return root; };
  for (const name of ['open', 'write', 'writeln']) { // these can take listeners away
    const real = Document.prototype[name];
    Document.prototype[name] = function (...given) { const back = real.apply(this, given); guard(window); return back; };
  }
  new MutationObserver(() => document.querySelectorAll('script[type=speculationrules]').forEach(e => e.remove()))
    .observe(document, {childList: true, subtree: true});
})()"""


def is_address(text: str) -> bool:
    return text.lower().startswith(("http://", "https://"))


def origin(address: str) -> str:
    """The scheme, host and port as a browser writes them."""
    parts = urlsplit(address)
    host = (parts.hostname or "").lower()
    try:
        host = host if host.isascii() else host.encode("idna").decode()
        port = parts.port
    except (UnicodeError, ValueError):
        return ""
    host = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{host}" + (f":{port}" if port and port != USUAL_PORTS.get(parts.scheme) else "")


def is_local(address: str) -> bool:
    host = (urlsplit(address).hostname or "").lower()
    return "\\" not in address and (host in LOCAL_HOSTS or host.endswith(".localhost"))


def without_queries(text: str) -> str:
    """Takes away what follows ? or # in any address, as it may hold a token."""
    return re.sub(r"(/[^\s?#'\"]*)[?#][^\s'\")]+", r"\1", text)


def is_risky_place(address: str) -> bool:
    return bool(RISKY_PLACE.search(address)) and not PICTURES_AND_CODE.search(re.split("[?#]", address)[0])


def _is_from_extension(asked: dict) -> bool:
    """Whether Chrome's own extensions asked, such as the one for reading documents offline."""
    return any(name.lower() in ("origin", "referer") and value.startswith("chrome-extension://")
               for name, value in asked.get("headers", {}).items())


def _same_page(one: str, other: str) -> bool:
    a, b = urlsplit(one), urlsplit(other)
    return (origin(one), a.path or "/", a.query) == (origin(other), b.path or "/", b.query)


@dataclass(frozen=True)
class Fence:
    """What a page may ask for while it is explored."""
    start: str  # the address given by the user
    lets_send: bool = False
    safe_paths: tuple[str, ...] = ()  # that the user says are safe although they look risky
    looks_only: bool = False  # for a live site

    @property
    def page_scripts(self) -> tuple[str, ...]:
        return (QUIET_PAGE, NO_LIVE_LINES) if self.looks_only else (QUIET_PAGE,)

    def counts(self, url: str) -> bool:
        """Whether a request only counts visits or shows adverts, which is left out on a live site."""
        parts = urlsplit(url)
        host = f".{(parts.hostname or '').lower()}"
        return self.looks_only and origin(url) != self.site and any(host.endswith(f".{c}") for c in COUNTERS) or (
            self.looks_only and bool(OWN_COUNTERS.match(parts.path)))

    def may_open(self, url: str) -> bool:
        """Whether a link on a live site only leads to something to read, as far as its address tells."""
        parts = urlsplit(url)
        keys = {k.casefold() for k, _ in parse_qsl(parts.query, keep_blank_values=True)}
        if NOT_PAGES.search(parts.path):
            return False
        return keys <= READING_KEYS and not ADDS.search(parts.path) and not is_risky_place(url)

    def leaves_alone(self, written: str, link: str) -> bool:
        """Whether a link should not be followed, from its address as written on the page and in full."""
        if link and urlsplit(link).path in self.safe_paths:
            return False
        return is_risky_place(written) or bool(self.looks_only and link and not self.may_open(link))

    @property
    def site(self) -> str:
        return origin(self.start)

    def leaves(self, kind: str, url: str, is_main: bool) -> bool:
        return is_main and kind == "Document" and origin(url) != self.site

    def allows(self, kind: str, method: str, url: str, is_main: bool) -> bool:
        if self.leaves(kind, url, is_main):
            return False
        parts = urlsplit(url)
        is_known = _same_page(url, self.start) or (origin(url) == self.site and parts.path in self.safe_paths)
        is_code = kind in ("Script", "Stylesheet") and SOURCE_CODE.search(parts.path)
        if not is_known and not is_code and is_risky_place(f"{parts.path}?{parts.query}"):
            return False
        if self.looks_only and is_main and kind == "Document" and not is_known and not self.may_open(url):
            return False
        may_send = self.lets_send and method != "DELETE" and kind in ("XHR", "Fetch")
        return method in READS or (may_send and origin(url) == self.site)


class Channel:
    """One open line. Everything asked of a page through it ends when it is closed."""

    def __init__(self, url: str):
        self._socket = websocket.create_connection(url, timeout=ANSWER_TIME, suppress_origin=True)
        self._numbers = itertools.count(1)
        self._answers: dict[int, dict] = {}
        self._awaited: set[int] = set()
        self._news = threading.Condition()
        self._sending = threading.Lock()
        self._is_open = True
        self._fence: Fence | None = None
        self._main_frame: str | None = None
        self.errors: list[tuple[str, bool]] = []  # and whether each may come from a refusal
        self.has_left = False
        self.led_to = ""  # the other site it was sent to
        self.refused: list[str] = []  # requests that could have changed something
        self._refused_at = -SOON
        self._has_left_out_code = False  # a counter that the page may expect to find
        self._inside: list[str] = []  # frames and workers of the page
        self.windows = 0  # that the site tried to open
        threading.Thread(target=self._listen, daemon=True).start()

    def close(self) -> None:
        self._is_open = False
        self._socket.close()

    def ask(self, method: str, **details) -> dict:
        number = next(self._numbers)
        self._awaited.add(number)
        self._send(number, method, details)
        with self._news:
            self._news.wait_for(lambda: number in self._answers or not self._is_open, ANSWER_TIME)
            answer = self._answers.pop(number, None)
            self._awaited.discard(number)
        if answer is None:
            raise MaestroError("The browser stopped answering.")
        if "error" in answer:
            raise MaestroError(f"The browser refused {method}: {answer['error'].get('message', '')}")
        return answer.get("result", {})

    def read(self, script: str):
        answer = self.ask("Runtime.evaluate", expression=script, returnByValue=True)
        if "exceptionDetails" in answer:
            raise MaestroError("The page could not be read.")
        return answer.get("result", {}).get("value")

    def put_up(self, fence: Fence) -> None:
        """Keeps the page, and every frame and worker in it, inside the fence."""
        self._fence = fence
        self._main_frame = self.ask("Page.getFrameTree")["frameTree"]["frame"]["id"]
        self.ask("Page.enable")
        for script in fence.page_scripts:
            self.ask("Page.addScriptToEvaluateOnNewDocument", source=script)
        self.ask("Page.setInterceptFileChooserDialog", enabled=True)
        self.ask("Page.setDownloadBehavior", behavior="deny")
        self.ask("Network.enable")
        self.ask("Network.setBypassServiceWorker", bypass=True)
        self.ask("Fetch.enable", patterns=[{"urlPattern": "*"}])
        self.ask("Target.setAutoAttach", autoAttach=True, waitForDebuggerOnStart=True, flatten=True)

    def take_down(self) -> None:
        """Leaves the site before the fence goes, or what a page has put off until later would then be sent."""
        if not self._fence:
            return
        try:
            for session in self._inside:
                self._tell("Emulation.setScriptExecutionDisabled", session, value=True)
            self.ask("Emulation.setScriptExecutionDisabled", value=True)
            self.ask("Page.navigate", url="about:blank")
            time.sleep(LEAVING_TIME)  # so that the last requests are judged while the fence is up
            self.ask("ServiceWorker.enable")
            self.ask("ServiceWorker.stopAllWorkers")
        except MaestroError:
            return  # the page or the browser has gone, and the site with it

    def guard_browser(self, page: Channel) -> None:
        """For the line to the browser itself. Some frames start before the page's own fence reaches them, so what they
        ask for is judged here again. A new window is held before it asks for anything, and closed."""
        self._fence, self._main_frame, self.refused = page._fence, page._main_frame, page.refused
        self.ask("Fetch.enable", patterns=[{"urlPattern": "*"}])
        self.ask("Target.setAutoAttach", autoAttach=True, waitForDebuggerOnStart=True, flatten=True, filter=[{"type": "page"}])

    def _tell(self, method: str, session: str | None = None, **details) -> None:
        self._send(next(self._numbers), method, details, session)

    def _send(self, number: int, method: str, details: dict, session: str | None = None) -> None:
        message = {"id": number, "method": method, "params": details, **({"sessionId": session} if session else {})}
        try:
            with self._sending:
                self._socket.send(json.dumps(message))
        except (OSError, websocket.WebSocketException) as error:
            raise MaestroError("The browser closed.") from error

    def _listen(self) -> None:
        while self._is_open:
            try:
                message = json.loads(self._socket.recv())
                if "id" in message:
                    with self._news:
                        if message["id"] in self._awaited:
                            self._answers[message["id"]] = message
                            self._news.notify_all()
                else:
                    self._hear(message.get("method"), message.get("params", {}), message.get("sessionId"))
            except websocket.WebSocketTimeoutException:
                continue
            except (OSError, ValueError, websocket.WebSocketException, MaestroError):
                break
        with self._news:
            self._is_open = False
            self._news.notify_all()

    def _hear(self, event: str | None, details: dict, session: str | None) -> None:
        if event == "Runtime.exceptionThrown":
            what = details.get("exceptionDetails", {})
            words = what.get("exception", {}).get("description") or what.get("text") or "Unknown error"
            message = str(words).split("\n")[0]
            is_missing = self._has_left_out_code and re.search("is not (?:defined|a function)|undefined", message)
            self.errors.append((message, bool(is_missing) or time.monotonic() - self._refused_at < SOON))
        elif event == "Page.javascriptDialogOpening":
            # "No" is the safe answer, except to the question whether to leave the page.
            self._tell("Page.handleJavaScriptDialog", session, accept=details.get("type") == "beforeunload")
        elif event == "Fetch.requestPaused":
            self._judge(details, session)
        elif event == "Target.attachedToTarget":
            self._meet(details)

    def _judge(self, details: dict, session: str | None) -> None:
        asked, number = details["request"], details["requestId"]
        kind, is_main = details.get("resourceType", ""), details.get("frameId") == self._main_frame
        if self._fence.counts(asked["url"]):
            self._has_left_out_code = self._has_left_out_code or kind == "Script"
            self._answer_with_nothing(number, session)
            return
        if self._fence.allows(kind, asked["method"], asked["url"], is_main):
            self._tell("Fetch.continueRequest", session, requestId=number)
            return
        if self._fence.leaves(kind, asked["url"], is_main):
            self.has_left, self.led_to = True, origin(asked["url"])
        elif not _is_from_extension(asked):  # which is stopped too, but is not the site's doing
            self.refused.append(f"{asked['method']} {urlsplit(asked['url']).path}")
            self._refused_at = time.monotonic()
        self._tell("Fetch.failRequest", session, requestId=number, errorReason="Aborted")

    def _answer_with_nothing(self, number: str, session: str | None) -> None:
        """For a counter: an empty answer, as a page may show an error if it gets none."""
        headers = {"Access-Control-Allow-Origin": self._fence.site, "Access-Control-Allow-Credentials": "true",
                   "Access-Control-Allow-Headers": "content-type", "Content-Type": "text/javascript"}
        nothing = base64.b64encode(b"{}").decode()  # can be read as data and as a script
        self._tell("Fetch.fulfillRequest", session, requestId=number, responseCode=200, body=nothing,
                   responseHeaders=[{"name": k, "value": v} for k, v in headers.items()])

    def _meet(self, details: dict) -> None:
        """Something new has started and is held: a window, a frame from another site, or a worker."""
        session, is_held = details["sessionId"], details.get("waitingForDebugger")
        if details["targetInfo"]["type"] == "page":
            if is_held:
                self.windows += 1
                self._tell("Target.closeTarget", targetId=details["targetInfo"]["targetId"])
            return
        self._inside.append(session)
        self._tell("Page.enable", session)
        for script in self._fence.page_scripts:
            self._tell("Page.addScriptToEvaluateOnNewDocument", session, source=script)
        if self._fence.looks_only and "worker" in details["targetInfo"]["type"]:
            self._tell("Runtime.evaluate", session, expression=NO_LIVE_LINES)
        self._tell("Fetch.enable", session, patterns=[{"urlPattern": "*"}])
        self._tell("Target.setAutoAttach", session, autoAttach=True, waitForDebuggerOnStart=True, flatten=True)
        self._tell("Runtime.runIfWaitingForDebugger", session)

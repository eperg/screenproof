"""Uses and watches a web page through Chrome's own control channel, on this computer only.

Maestro starts the browser and takes the pictures. This sets the page up for a persona, finds what can be pressed,
notes what is broken, and keeps the explorer on the site it was given.
"""

from __future__ import annotations

import base64
import re
import time
from pathlib import Path

import websocket

from .browser import Browser
from .channel import Channel, Fence, without_queries
from .maestro import WEB_DEVICE, Maestro, MaestroError
from .personas import Persona
from .screen import Box, Element, Screen

LOOK = (Path(__file__).parent / "look.js").read_text(encoding="utf-8")
# Read from the page itself: how the server answered, and pictures that did not load.
BROKEN = """(() => { const n = performance.getEntriesByType('navigation')[0]; return {
  status: n && n.responseStatus || 0, path: n ? new URL(n.name).pathname : '',
  pictures: [...document.images].filter(i => i.complete && !i.naturalWidth && i.currentSrc)
    .filter(i => i.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}))
    .map(i => [i, i.getBoundingClientRect()])
    .filter(([, r]) => r.width > 4 && r.height > 4 && r.top < innerHeight && r.bottom > 0 && r.left < innerWidth && r.right > 0)
    .map(([i, r]) => ({name: i.alt || new URL(i.currentSrc, location.href).pathname.split('/').pop(),
                       box: [r.left, r.top, r.right, r.bottom]}))
} })()"""
# A page that empties itself says it is loading for ever, so one that has finished once is not waited for again.
HAS_LOADED = "document.readyState === 'complete' || performance.getEntriesByType('navigation')[0]?.loadEventEnd > 0"
LOAD_TIME = 15
BLANK_TIME = 4
PAUSE = 0.3
DEFAULT_FONT = 16
DEFAULT_FIXED_FONT = 13
# What a browser, or a common library, says itself when a request is refused.
REFUSAL = re.compile(r"(Uncaught )?((TypeError: )?(Failed to fetch|Load failed)|AxiosError: Network Error|AbortError\b.*)\.?")


class Page:
    """The page Maestro is using, followed when the site opens another."""

    def __init__(self, maestro: Maestro, browser: Browser):
        self._maestro, self.browser = maestro, browser
        self._persona: Persona | None = None
        self._fence: Fence | None = None
        self._url: str | None = None
        self.channel: Channel | None = None
        self.windows: Channel | None = None  # to the browser itself, to close what the site opens

    def prepare(self, persona: Persona | None, fence: Fence | None = None) -> None:
        """Starts the browser if needed, and sets it up before the site is opened."""
        self._persona, self._fence = persona, fence
        if self.browser.page() is None:
            self._maestro.run(WEB_DEVICE, "url: about:blank\n---\n- launchApp\n", {})
        self.release()
        if not self.follow():
            raise MaestroError("The browser could not be reached, so it could not be set up.")

    def follow(self) -> bool:
        """Keeps a line open to the page in use, with the same settings. False if there is none."""
        url = self.browser.page()
        if url is None:
            return False
        if self.channel is None or url != self._url:
            self.release()
            try:
                self._connect(url)
            except (OSError, websocket.WebSocketException, MaestroError):
                self.release()  # a page that is only half set up must not be used
                return False
        return True

    def _connect(self, url: str) -> None:
        self.channel, self._url = Channel(url), url
        self.channel.ask("Runtime.enable")
        self._dress()
        if self._fence:
            self.channel.put_up(self._fence)
            self.windows = Channel(self.browser.address())
            self.windows.guard_browser(self.channel)

    def release(self) -> None:
        """Chrome drops every setting made here when the line closes."""
        if self.channel:
            self.channel.take_down()
        for line in filter(None, (self.channel, self.windows)):
            line.close()
        self.channel, self.windows, self._url = None, None, None

    def _dress(self) -> None:
        if not self._persona:
            return
        ask, person = self.channel.ask, self._persona
        if person.screen:
            width, height = person.screen
            ask("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=2, mobile=True)
        ask("Page.setFontSizes", fontSizes={"standard": round(DEFAULT_FONT * person.text_size),
                                            "fixed": round(DEFAULT_FIXED_FONT * person.text_size)})
        ask("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": person.theme}])
        if person.language:
            agent = self.channel.read("navigator.userAgent")
            ask("Network.setUserAgentOverride", userAgent=agent, acceptLanguage=person.language)
            ask("Emulation.setLocaleOverride", locale=person.language)

    def take_errors(self) -> list[tuple[str, bool]]:
        """Script errors since this was last asked, each once, and whether each may come from a request we refused."""
        if not self.channel:
            return []
        found, self.channel.errors = self.channel.errors, []
        return list(dict.fromkeys((without_queries(e), may_be_ours) for e, may_be_ours in found
                                  if not (may_be_ours and REFUSAL.fullmatch(e))))

    def picture(self) -> bytes | None:
        """The page as it is shown. Maestro's own picture is sometimes of the whole window, when the page is set to phone size."""
        try:
            return base64.b64decode(self.channel.ask("Page.captureScreenshot", format="png")["data"]) if self.channel else None
        except (MaestroError, KeyError, ValueError):
            return None

    def words(self, scale: float) -> list[dict] | None:
        """Every piece of text in view with its place in the picture. Maestro leaves out text that stands beside other items."""
        try:
            seen = self.channel.read(LOOK) if self.channel else None
        except MaestroError:
            return None
        found = seen["texts"] if seen else []
        return [{"text": t["name"], "box": _scaled(t["box"], scale), "size": t["size"],
                 "lines": [_scaled(line, scale) for line in t["lines"]]} for t in found] or None

    def broken(self) -> dict:
        try:
            return (self.channel.read(BROKEN) if self.channel else None) or {}
        except MaestroError:
            return {}


class Website:
    """The few things the explorer does to a website. It takes the place of a phone."""

    start_label = "Open the site"
    elsewhere = "another site or a new window"

    def __init__(self, page: Page, fence: Fence):
        self._page, self.app = page, fence.start
        self._fence = fence
        self._site = fence.site
        self._windows = self._refused = 0
        self.refused_after: dict[str, None] = {}  # what was done just before a request was refused

    @property
    def _channel(self) -> Channel:
        if not self._page.channel:
            raise MaestroError("The browser closed.")
        return self._page.channel

    def open(self, address: str) -> None:
        self._channel.has_left = False
        self._channel.ask("Page.navigate", url=address)
        self._wait()

    def restart(self) -> None:
        self.open(self.app)
        if not self.is_in_app():
            other = self._channel.led_to
            hint = f" It leads to {other}, so give that address if it is the right site." if other else ""
            raise MaestroError(f"{without_queries(self.app)} did not open.{hint}")

    def act(self, action) -> None:
        if action.kind == "open":
            self.open(action.key[1])
            self._note(action.label)
            return
        if self._fence.looks_only and action.kind != "scroll":
            raise MaestroError("Nothing may be pressed on a live site.")  # a fault in the explorer, which never asks for this
        self._channel.has_left = False
        x, y = action.point
        if action.kind == "scroll":
            self._mouse("mouseWheel", x, y, deltaX=0, deltaY=action.point[1] - action.end[1])
        else:
            # A link to this same site is opened here and not in a new tab.
            self._channel.read(f"document.elementFromPoint({x}, {y})?.closest('a[target]')?.removeAttribute('target')")
            self._mouse("mouseMoved", x, y)
            for event in ("mousePressed", "mouseReleased"):
                self._mouse(event, x, y, button="left", clickCount=1)
        self._wait()
        self._note(action.label)

    def _note(self, label: str) -> None:
        """Notes what the fence has stopped since the last time."""
        windows, refused = self._page.windows.windows if self._page.windows else 0, len(self._channel.refused)
        if windows > self._windows:
            self._channel.has_left = True
        if refused > self._refused:
            self.refused_after[label] = None
        self._windows, self._refused = windows, refused

    @property
    def refused(self) -> list[str]:
        return list(dict.fromkeys(self._page.channel.refused)) if self._page.channel else []

    def _mouse(self, event: str, x: int, y: int, **details) -> None:
        self._channel.ask("Input.dispatchMouseEvent", type=event, x=x, y=y, **details)

    def _wait(self) -> None:
        until = time.monotonic() + LOAD_TIME
        time.sleep(PAUSE)
        while time.monotonic() < until and not self._read_safely(HAS_LOADED):
            time.sleep(PAUSE)

    def is_blank(self) -> bool:
        """Whether nothing is on the page, even after a moment."""
        until = time.monotonic() + BLANK_TIME
        while self._read_safely("!document.body || !(document.body.innerText.trim() || document.body.querySelector('*'))"):
            if time.monotonic() >= until:
                return True
            time.sleep(PAUSE)
        return False

    def _read_safely(self, script: str):
        try:
            return self._channel.read(script)
        except MaestroError:  # the page was changing
            return None

    def back(self, _screen: Screen) -> bool:
        return False  # each page has an address, and opening it is surer than going back

    def close_keyboard(self) -> bool:
        return True

    def leave_other_app(self) -> None:
        self._channel.has_left = False

    def is_in_app(self) -> bool:
        return not self._channel.has_left and self._read_safely("location.origin") == self._site

    def has_crashed(self) -> bool:
        return False

    def language(self) -> str | None:
        return (self._channel.read(LOOK) or {}).get("language") or None

    def screen(self) -> Screen:
        """What can be seen and pressed now."""
        seen = self._channel.read(LOOK)
        if not seen:
            raise MaestroError("The page could not be read.")
        items = [{"box": b, "scroll": True} for b in seen["areas"]] + seen["texts"] + seen["presses"]
        elements = tuple(_element(number, item, self._fence) for number, item in enumerate(items))
        return Screen("web", seen["width"], seen["height"], elements, address=seen["address"], language=seen["language"])


def _scaled(box: list[int], scale: float) -> list[int]:
    return [round(v * scale) for v in box]


def _element(number: int, item: dict, fence: Fence) -> Element:
    kind = item.get("kind", "")
    point = item.get("point")
    return Element(
        index=number, ancestors=(), box=Box(*item["box"]), text=item.get("all", ""), name=item.get("name", ""), kind=kind,
        clickable=kind in ("press", "submit", "risky", "link", "other"), scrollable=bool(item.get("scroll")), is_leaf=True,
        enabled=item.get("enabled", True), rid=item.get("id", ""), point=tuple(point) if point else None,
        is_risky=kind in ("submit", "risky") or fence.leaves_alone(item.get("place", ""), item.get("to", "")),
        leads_away=kind == "other", link=item.get("to", ""))

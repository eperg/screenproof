"""Opens every screen it can reach in an Android app, without a flow and without an AI model.

It keeps a list of the things it has not tried on each screen. When a screen has none left it goes back,
or starts the app again and taps its way to a screen that has. It never taps a button whose name is on the
list of words to avoid, or a button with no name, as nothing tells it what such a button does.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from . import android, iphone
from .layers import visible_box
from .maestro import Maestro, MaestroError
from .screen import TEXT_VIEW, Box, Element, Screen, is_ios_status

# Starts of words on buttons that are never tapped. All languages are always used, as an app may mix them.
AVOID_BY_LANGUAGE = {
    "en": ("pay", "buy", "purchase", "checkout", "check out", "order", "book", "subscribe", "donate", "transfer", "withdraw",
           "refund", "delete", "remove", "erase", "clear", "reset", "cancel", "deactivate", "close account", "confirm", "submit",
           "send", "publish", "post", "share", "invite", "call", "report", "block", "sign out", "log out", "logout", "uninstall",
           "accept", "save", "agree", "apply", "allow", "top up", "add funds", "add money", "upgrade", "renew", "trial"),
    "de": ("bezahl", "zahl", "jetzt bezahl", "kauf", "bestell", "buch", "abonnier", "spend", "überweis", "auszahl", "erstatt",
           "lösch", "entfern", "zurücksetz", "abbrech", "stornier", "kündig", "bestätig", "absend", "send", "veröffentlich",
           "teil",
           "einlad", "anruf", "meld", "blockier", "abmeld", "auslogg", "akzeptier", "speicher", "zustimm",
           "sofortkauf", "aufladen"),
    "fr": ("pay", "achet", "command", "réserv", "abonn", "donn", "vir", "retir", "rembours", "supprim", "effac", "réinitialis",
           "annul", "désactiv", "confirm", "valid", "envoy", "publi", "partag", "invit", "appel", "signal", "bloqu", "déconn",
           "se déconn", "accept", "enregistr"),
    "es": ("pag", "compr", "pedi", "reserv", "suscri", "dona", "transfer", "retir", "reembols", "elimin", "borr", "quit",
           "restablec", "cancel", "desactiv", "confirm", "envi", "public", "compart", "invit", "llam", "denunci", "bloque",
           "cerrar sesión", "salir", "acept", "guard"),
    "pt": ("pag", "compr", "ped", "reserv", "assin", "doa", "transfer", "saca", "reembols", "exclu", "apag", "remov", "elimin",
           "redefin", "cancel", "desativ", "confirm", "envi", "public", "compartilh", "convid", "ligar", "denunci",
           "bloque", "sair",
           "termin", "aceit", "salv", "guard"),
    "it": ("pag", "acquist", "compr", "ordin", "prenot", "abbon", "dona", "trasfer", "prelev", "rimbors", "elimin", "cancell",
           "rimuov", "reimpost", "annull", "disattiv", "conferm", "invi", "pubblic", "condivid", "chiam", "segnal", "blocc",
           "esci",
           "accett", "salv"),
    "nl": ("betaal", "koop", "kopen", "bestel", "boek", "reserveer", "abonn", "doneer", "overmak", "terugbetal", "verwijder",
           "wis",
           "annuleer", "opzeg", "bevestig", "verstuur", "verzend", "stuur", "plaats", "deel", "uitnodig", "bel",
           "meld", "blokkeer",
           "uitlog", "log uit", "accepteer", "akkoord", "opslaan"),
    "pl": ("zapłać", "płać", "płat", "kup", "zamów", "rezerw", "subskryb", "przelej", "wypłać", "zwrot", "usuń", "skasuj",
           "wyczyść",
           "anuluj", "potwierdź", "wyślij", "opublikuj", "udostępnij", "zaproś", "zadzwoń", "zgłoś", "zablokuj", "wyloguj",
           "akceptuj", "zapisz", "zgadzam"),
    "ar": ("ادفع", "دفع", "شراء", "اشتر", "طلب", "اطلب", "احجز", "حجز", "اشترك", "تبرع", "تحويل", "سحب", "استرداد", "حذف", "احذف",
           "إزالة", "مسح", "إلغاء", "تأكيد", "أكد", "إرسال", "أرسل", "نشر", "مشاركة", "دعوة", "اتصال", "اتصل", "إبلاغ", "حظر",
           "خروج", "قبول", "موافق", "حفظ"),
}
# On a live site a link is only opened by its address, so "Book now" is a page to read. A link that starts with one of
# these is still left alone, as its address may not say what it does.
AVOID_LINKS = (
    "delete", "remove", "erase", "cancel", "deactivate", "confirm", "unsubscribe", "sign out", "log out", "logout",
    "lösch", "entfern", "stornier", "kündig", "bestätig", "abmeld", "auslogg",
    "supprim", "annul", "désactiv", "déconn", "se déconn",
    "elimin", "borr", "desactiv", "cerrar sesión", "exclu", "apag", "remov", "desativ", "sair", "cancell", "rimuov", "disattiv",
    "conferm", "esci", "verwijder", "opzeg", "bevestig", "uitlog", "log uit", "usuń", "skasuj", "anuluj", "potwierdź", "wyloguj",
    "حذف", "احذف", "إزالة", "إلغاء", "تأكيد", "خروج")
AVOID_LINK_WORDS = re.compile(
    r"(?:add|empty|unfollow|opt out|stop (?:these|receiving|sending|all|emails?)|ajouter|vider|añadir|vaciar|adicionar|esvaziar"
    r"|aggiungi|svuota|toevoegen|leegmaken|dodaj|opróżnij|أضف|إضافة|إفراغ)\b|.*\b(?:hinzufügen|leeren|warenkorb)\b", re.I)
# These only count as whole words, or "ja" would also stop "January".
AVOID_WHOLE = ("ok", "okay", "yes", "ja", "oui", "sí", "sì", "sim", "نعم")
ANYWHERE = 5  # words this long count in the middle of a longer one, as in the German "Kontolöschung"
KNOWN_LETTERS = re.compile(r"[a-z\u00c0-\u024f\u0600-\u06ff\u0750-\u077f\W\d_]*", re.I)
PHONE_NUMBER = re.compile(r"\d(?:[\s().-]*\d){8,}")  # tapping one may start a call
SAME_SCREEN = 0.7
MAX_SCROLLS = 6
BACKDROP = 0.5
MIN_SCROLL_HEIGHT = 0.35
PAUSE = 0.8
LONG_TEXT = 60
START_TRIES = 10
EVERYTHING_TRIED = "Every button it could safely tap was tried."


class ExploreError(ValueError):
    """An exploration that cannot be started as asked."""


class OutsideApp(Exception):
    """Another app is in front, so its screen must not be kept."""


class BlankPage(OutsideApp):
    """Nothing is left on the page, so there is nothing to look at."""


@dataclass(frozen=True)
class Exploration:
    """Takes the place of a flow in a run."""
    app: str
    max_screens: float = 40
    minutes: float = 10
    avoid: tuple[str, ...] = ()  # words to leave alone, besides the ones above
    covers: tuple[str, ...] = ()  # languages that the added words are enough for
    allow: tuple[str, ...] = ()  # full names of buttons that are safe although a word says otherwise
    name: str = "Explore"
    is_web: bool = False  # then the app is the address of a site
    lets_send: bool = False  # whether a site's own scripts may send data to it
    safe_paths: tuple[str, ...] = ()  # addresses on the site that are safe although they look risky
    looks_only: bool = False  # for a live site: links are opened by their address, and nothing is pressed
    is_split: bool = True
    steps: tuple = ()
    typed: tuple[str, ...] = ()

    @property
    def path(self) -> Path:
        return Path(urlsplit(self.app).hostname or "website") if self.is_web else Path(self.app)

    @property
    def app_id(self) -> str | None:
        return None if self.is_web else self.app

    def leaves_alone(self, name: str, everything: str = "") -> bool:
        """Whether a button may do harm, from its name and from every word on it or given to it by the developer."""
        if name.casefold() in (n.casefold() for n in self.allow):
            return False
        text = f"{name} {everything}"
        if not self.covers and not KNOWN_LETTERS.fullmatch(text):
            return True  # a script none of the words are written in, so "delete" would not be recognised
        if PHONE_NUMBER.search(text) or any(re.search(rf"\b{w}\b", text, re.I) for w in AVOID_WHOLE):
            return True
        words = [w for group in AVOID_BY_LANGUAGE.values() for w in group] + list(self.avoid)
        # Arabic joins short words to the front of a word, so its words count anywhere.
        return any(re.search(re.escape(w) if len(w) >= ANYWHERE or w[0] >= "\u0600" else rf"\b{re.escape(w)}", text, re.I)
                   for w in words)

    def leaves_link_alone(self, name: str) -> bool:
        """The same for a link on a live site, which is opened and not pressed."""
        said = name.casefold()
        if said in (n.casefold() for n in self.allow):
            return False
        if said.startswith(AVOID_LINKS) or AVOID_LINK_WORDS.match(said):
            return True
        return any(re.search(rf"\b{re.escape(w)}", said, re.I) for w in self.avoid)

    def knows(self, language: str) -> bool:
        known = {*AVOID_BY_LANGUAGE, *(c.casefold() for c in self.covers)}
        return re.split("[-_]", language.casefold())[0] in known

    def check_languages(self, languages: list[str | None]) -> None:
        """Stops an exploration in a language whose word for "delete" we do not know."""
        unknown = [v for v in languages if v and not self.knows(v)]
        if unknown:
            code = unknown[0].split("-")[0]
            raise ExploreError(f"ScreenProof does not know which buttons and links are risky in the language {unknown[0]}. "
                               f"Give the words for "
                               f"pay, delete, send and so on with --avoid, and confirm with --avoid-covers {code}.")


@dataclass(frozen=True)
class Action:
    label: str
    key: tuple
    kind: str  # tap, field, scroll, or open for the address of a web page
    point: tuple[int, int] = (0, 0)  # in the phone's own pixels, not those of the picture, which may be smaller
    end: tuple[int, int] = (0, 0)


@dataclass
class Place:
    """A screen of the app, and what has been tried on it."""
    marks: frozenset[str]
    path: tuple[Action, ...]
    page: Place | None  # the unscrolled screen, for one that was scrolled
    tried: set[tuple] = field(default_factory=set)
    todo: list[Action] = field(default_factory=list)
    is_lost: bool = False
    address: str = ""

    @property
    def scrolls(self) -> int:
        return sum(1 for _ in _trailing_scrolls(self.path))


def _trailing_scrolls(path: tuple[Action, ...]):
    for action in reversed(path):
        if action.kind != "scroll":
            return
        yield action


class Phone:
    """The few things the explorer does to a phone."""

    start_label = "Start the app"
    elsewhere = "another app"

    def __init__(self, maestro: Maestro, device_id: str, app: str):
        self._maestro, self._id, self.app = maestro, device_id, app
        self._crashes = android.crashes(device_id, app)

    def _do(self, command: str) -> bool:
        return self._maestro.run(self._id, f"appId: {self.app}\n---\n- {command}\n", {}).ok

    def act(self, action: Action) -> None:
        start = f'"{action.point[0]},{action.point[1]}"'
        if action.kind == "scroll":
            self._do(f'swipe: {{start: {start}, end: "{action.end[0]},{action.end[1]}", duration: 500}}')
        else:
            self._do(f"tapOn: {{point: {start}, retryTapIfNoChange: false}}")

    def back(self, _screen: Screen) -> bool:
        """Goes back one screen, if there is a safe way to."""
        self._do("back")
        return True

    def close_keyboard(self) -> bool:
        self._do("back")
        return True

    def leave_other_app(self) -> None:
        self._do("back")

    def restart(self) -> None:
        self._do("launchApp")
        self._wait_until_open()

    def _wait_until_open(self) -> None:
        for _ in range(START_TRIES):
            if self.is_in_app():
                return
            time.sleep(PAUSE)
        raise MaestroError(f"{self.app} did not open. Check that it is installed.")

    def is_in_app(self) -> bool:
        return android.app_in_front(self._id) == self.app

    def has_crashed(self) -> bool:
        """Whether the app crashed since this was last asked."""
        now = android.crashes(self._id, self.app)
        if now is None:  # no answer says nothing about the app, and must not make old crashes look new
            return False
        is_new, self._crashes = self._crashes is not None and now > self._crashes, now
        return is_new


class IPhone(Phone):
    """The same for an iPhone simulator, which has no back button."""

    def __init__(self, maestro: Maestro, device_id: str, app: str):
        self._maestro, self._id, self.app = maestro, device_id, app

    def restart(self) -> None:
        self._do("launchApp")
        if iphone.is_in_front(self._id, self.app) is None:
            raise MaestroError("The explorer needs an iPhone simulator, and could not read this one. "
                               "It does not work on a real iPhone.")
        self._wait_until_open()

    def back(self, screen: Screen) -> bool:
        """Presses the app's own Back button. Swiping from the edge is not used, as it can set off a row's delete action."""
        point = _back_point(screen) if self.is_in_app() else None
        return point is not None and self._do(f'tapOn: {{point: "{point[0]},{point[1]}", retryTapIfNoChange: false}}')

    def close_keyboard(self) -> bool:
        return self._do("hideKeyboard")

    def leave_other_app(self) -> None:
        """Nothing is safe to press in another app. The app is opened again instead."""

    def is_in_app(self) -> bool:
        return bool(iphone.is_in_front(self._id, self.app))

    def has_crashed(self) -> bool:
        return not self.is_in_app() and iphone.has_closed(self._id, self.app)


Look = Callable[[str], tuple[str, Screen]]
Peek = Callable[[], Screen]


class Explorer:
    def __init__(self, plan: Exploration, phone: Phone, look: Look, peek: Peek, say: Callable[[str], None],
                 clock: Callable[[], float] = time.monotonic):
        self._plan, self._phone, self._look, self._peek, self._say = plan, phone, look, peek, say
        self._deadline = clock() + plan.minutes * 60
        self._clock = clock
        self.places: list[Place] = []
        self.steps: list[dict] = []
        self.crashes: list[tuple[str, str | None]] = []
        self.left_alone: dict[str, None] = {}
        self.left_app: dict[str, None] = {}
        self.unnamed: set[tuple] = set()
        self.covered: set[tuple] = set()
        self.taps = 0
        self._here: Place | None = None
        self._keyboard_open = False
        self._missed = 0
        self._screens: set[str] = set()
        self._opened: set[tuple] = set()  # links, which lead to the same page wherever they are
        self.other_sites: set[str] = set()
        self.unknown_languages: set[str] = set()
        self.not_pressed: set[str] = set()  # buttons, on a live site

    def run(self) -> str:
        """Explores until nothing is left or a limit is reached, and says which."""
        self._start()
        while True:
            if self._clock() >= self._deadline:
                return f"The time limit of {self._plan.minutes:g} minutes was reached."
            if len(self._screens) >= self._plan.max_screens:
                return f"The limit of {self._plan.max_screens:g} screens was reached."
            target = self._next()
            if target is None:
                return "Every link it could safely open was opened." if self._plan.looks_only else EVERYTHING_TRIED
            # A link is opened by its address, from anywhere, when the site is only looked at.
            if self._here is not target and target.todo[0].kind != "open" and not self._travel(target):
                target.is_lost = True
                continue
            self._try(target, target.todo.pop(0))

    @property
    def not_reached(self) -> int:
        return self._missed + sum(len(p.todo) for p in self.places if p.is_lost)

    def _next(self) -> Place | None:
        for place in self.places:  # a scrolled screen shares what was tried with the screen it belongs to
            place.todo = [a for a in place.todo if a.key not in place.tried and a.key not in self._opened]
        open_places = [p for p in self.places if p.todo and not p.is_lost]
        if self._here in open_places:
            return self._here
        path = self._here.path if self._here else ()
        above = [p for p in open_places if p.path == path[:len(p.path)]]
        return max(above, key=lambda p: len(p.path)) if above else min(open_places, key=lambda p: len(p.path), default=None)

    def _start(self) -> None:
        for _ in range(START_TRIES):
            self._phone.restart()
            try:
                self._arrive(self._phone.start_label, ())
                return
            except OutsideApp:
                continue
        raise MaestroError(f"Another app keeps opening over {self._plan.app}.")

    def _arrive(self, label: str, path: tuple[Action, ...], page: Place | None = None, pressed_on: Place | None = None) -> Place:
        """Looks at the screen and finds it among the known ones, or adds it. A press may have left it where it was."""
        screen_id, screen = self._look(label)
        self._keyboard_open = screen.keyboard_top is not None
        self._screens.add(screen_id)
        self.steps.append({"label": label, "ok": True, "screen": screen_id})
        self._say(f"  ok    {label}")
        marks = _marks(screen)
        scrolls = sum(1 for _ in _trailing_scrolls(path))
        if screen.address:
            self._opened.add(("go", screen.address))
        same_page = [p for p in self.places if (p.scrolls, p.address) == (scrolls, screen.address)]
        if pressed_on and pressed_on.address == screen.address:
            same_page = [pressed_on, *same_page]
        place = next((p for p in same_page if _alike(p.marks, marks)), None)
        if place is None:
            place = Place(marks, path, page, address=screen.address)
            if page:
                place.tried = page.tried
            self.places.append(place)
        waiting = {a.key for a in place.todo}
        for action in self._actions(screen, scrolls):
            if action.key not in place.tried and action.key not in waiting:
                place.todo.append(action)
        # Positions can move, so what is still to do takes its place from the latest look.
        fresh = {a.key: a for a in self._actions(screen, scrolls)}
        place.todo = [fresh.get(a.key, a) for a in place.todo]
        self._here = place
        return place

    def _try(self, place: Place, action: Action) -> None:
        if action.key in place.tried:
            return
        place.tried.add(action.key)
        if action.key[0] == "go":
            self._opened.add(action.key)
        now = action if action.kind == "open" else self._now(action)
        if now is None:
            self._missed += 1
            return
        self._phone.act(now)
        self.taps += 1
        if self._phone.has_crashed():
            self._fail(now)
            return
        try:
            if not self._phone.is_in_app():
                raise OutsideApp
            self._follow(place, now)
        except OutsideApp as reason:
            self._come_back(now, isinstance(reason, BlankPage))

    def _follow(self, place: Place, action: Action) -> None:
        """Looks at where an action led."""
        if action.kind == "field":
            self._arrive(action.label, place.path, place.page)
            # Without a keyboard, closing it would leave the screen. If it stays open, the app is started again.
            self._here = place if not self._keyboard_open or self._phone.close_keyboard() else None
            return
        page = (place.page or place) if action.kind == "scroll" else None
        before = place.marks
        # A web page that a link leads to can be opened again by its address, with no need for the way there.
        is_link = action.key[0] == "go"
        path = (Action(f"Open {_short(urlsplit(action.key[1]).path)}", action.key, "open"),) if is_link else (*place.path, action)
        arrived = self._arrive(action.label, path, page, None if action.kind == "scroll" else place)
        if action.kind == "scroll" and arrived is not place and arrived.marks == before:
            arrived.todo = []

    def _fail(self, action: Action) -> None:
        self._say(f"  FAIL  {action.label}: the app closed unexpectedly")
        last = self.steps[-1]["screen"] if self.steps else None
        self.steps.append({"label": action.label, "ok": False, "screen": None})
        self.crashes.append((action.label, last))
        self._start()

    def _come_back(self, action: Action, is_blank: bool) -> None:
        """Another app is in front. It is not looked at, as its screens are not the app's."""
        if is_blank:
            self._say(f"  FAIL  {action.label}: the page was empty")
        else:
            self.left_app[action.label] = None
            self._say(f"  left  {action.label}: opened {self._phone.elsewhere}")
        self._phone.leave_other_app()
        self._here = None
        if not self._phone.is_in_app():
            self._start()

    def _travel(self, target: Place) -> bool:
        path = self._here.path if self._here else None
        if path is not None and path[:len(target.path)] == target.path:
            rest = path[len(target.path):]
            if all(a.kind == "tap" for a in rest):
                went_back = all(self._phone.back(self._peek()) for _ in rest)
                try:
                    if went_back and self._phone.is_in_app() and self._is_at(target):
                        return True
                except OutsideApp:
                    pass
        if not (target.path and target.path[0].kind == "open"):
            self._start()
        for number, action in enumerate(target.path, 1):
            if self._clock() >= self._deadline:
                return False
            if action.kind == "open":
                self._phone.open(action.key[1])
            else:
                now = self._now(action)
                if now is None:
                    return False
                self._phone.act(now)
            if self._phone.has_crashed() or not self._phone.is_in_app():
                self._here = None
                return False
            try:
                self._arrive(f"{action.label} (on the way back)", target.path[:number])
            except OutsideApp:
                self._here = None
                return False
        return self._here is target

    def _now(self, action: Action) -> Action | None:
        """The same action where it is at this moment, or None if it is gone. Nothing is tapped without this check."""
        screen = self._peek()
        if self._here is None or not _alike(self._here.marks, _marks(screen)) or not self._phone.is_in_app():
            self._here = None  # the app is not where it was, and a button of the same name may do something else
            return None
        return next((a for a in self._actions(screen, sum(1 for _ in _trailing_scrolls(self._path_here())))
                     if a.key == action.key), None)

    def _path_here(self) -> tuple[Action, ...]:
        return self._here.path if self._here else ()

    def _is_at(self, target: Place) -> bool:
        return self._arrive("Back", target.path, target.page) is target

    def _actions(self, screen: Screen, scrolls: int) -> list[Action]:
        found, count = [], {}
        if screen.language and not self._plan.knows(screen.language):
            self.unknown_languages.add(screen.language)
            return []
        for e in sorted((e for e in screen.elements if e.clickable and e.enabled), key=lambda e: (e.box.y1, e.box.x1)):
            box = visible_box(e, screen)
            if is_ios_status(e, screen) or (screen.platform == "ios" and e.rid == iphone.BACK_BUTTON):
                continue
            if e.leads_away:
                self.other_sites.add(_name(e, screen) or "a link with no name")
                continue
            if box is None or box.width * box.height > BACKDROP * screen.width * screen.height:
                continue
            name = _name(e, screen)
            if self._plan.looks_only and not e.link:
                if e.kind != "here":
                    self.not_pressed.add(name)
                continue
            point = e.point if screen.platform == "web" else _free_point(e, box, screen)
            by_name = self._plan.leaves_link_alone(name) if self._plan.looks_only else self._plan.leaves_alone(
                name, _every_word(e, screen))
            is_risky = e.is_risky or by_name
            # An iPhone does not say whether a box of text is for typing, and it may hold a link.
            if e.is_field and point and not (e.kind == TEXT_VIEW and is_risky):
                found.append(Action(f"Tap the field {_short(name) or 'with no name'}", ("field", name), "field", point))
                continue
            if not name:
                self.unnamed.add((round(e.box.x1), round(e.box.y1), _marks(screen)))
                continue
            if is_risky:
                self.left_alone[_short(name)] = None
                continue
            if self._plan.looks_only:
                found.append(Action(f"Open {_short(name)}", ("go", e.link), "open"))
                continue
            if point is None:
                self.covered.add((name, _marks(screen)))
                continue
            count[name] = count.get(name, 0) + 1
            key = ("go", e.link) if e.link else ("tap", name, count[name])
            found.append(Action(f"Tap {_short(name)}", key, "tap", point))
        scroll = _scroll(screen) if scrolls < MAX_SCROLLS else None
        down = [scroll(scrolls)] if scroll else []
        # On a live site each page is looked at in full before the next is opened.
        return [*down, *found] if self._plan.looks_only else [*found, *down]


def _scroll(screen: Screen) -> Callable[[int], Action] | None:
    areas = [e.box for e in screen.elements if e.scrollable and "Horizontal" not in e.kind and "Pager" not in e.kind
             and e.box.height >= MIN_SCROLL_HEIGHT * screen.height and _has_more_below(e, screen)]
    if not areas:
        return None
    box = max(areas, key=lambda b: b.width * b.height)
    x = round((box.x1 + box.x2) / 2)
    low, high = round(box.y1 + box.height * 0.8), round(box.y1 + box.height * 0.25)
    return lambda scrolls: Action("Scroll down", ("scroll", scrolls), "scroll", (x, low), (x, high))


def _has_more_below(area: Element, screen: Screen) -> bool:
    """An iPhone marks every page as scrolling, so what is on it must reach past the bottom."""
    return screen.platform != "ios" or any(area.index in e.ancestors and e.box.y2 > area.box.y2 + 1 for e in screen.elements)


def _name(e: Element, screen: Screen) -> str:
    own = e.name or " ".join(o.name for o in screen.elements if e.index in o.ancestors and o.name)
    return re.sub(r"\s+", " ", own).strip()


def _every_word(e: Element, screen: Screen) -> str:
    """All that is written on a button or said by a screen reader, and the developer's own names, such as payButton."""
    parts = [e, *(o for o in screen.elements if e.index in o.ancestors)]
    ids = " ".join(re.sub(r"([a-z])([A-Z])", r"\1 \2", p.rid).replace("_", " ").replace("-", " ") for p in parts)
    return " ".join([*(f"{p.name} {p.text}" for p in parts), ids])


def _free_point(e: Element, box: Box, screen: Screen) -> tuple[int, int] | None:
    """A place on the button that no other button covers, or None. The middle is tried first."""
    others = [o.box for o in screen.elements if o.clickable and o.index != e.index and o.index not in e.ancestors
              and not (o.index < e.index and o.box.intersection(e.box) == e.box)]
    for across, down in ((0.5, 0.5), (0.15, 0.5), (0.85, 0.5), (0.5, 0.2), (0.5, 0.8)):
        x, y = box.x1 + box.width * across, box.y1 + box.height * down
        if not any(o.x1 <= x <= o.x2 and o.y1 <= y <= o.y2 for o in others):
            return round(x), round(y)
    return None


def _back_point(screen: Screen) -> tuple[int, int] | None:
    """Where an iPhone app's Back button can be pressed, or None if something may lie over it."""
    buttons = [e for e in screen.elements if e.rid == iphone.BACK_BUTTON and e.clickable and e.enabled]
    bars = [e for e in screen.elements if e.kind == iphone.NAVIGATION_BAR]
    if len(buttons) != 1 or len(bars) > 1 or any(e.kind in iphone.OVER_THE_PAGE for e in screen.elements):
        return None
    box = visible_box(buttons[0], screen)
    return _free_point(buttons[0], box, screen) if box else None


def _short(name: str) -> str:
    return name if len(name) <= LONG_TEXT else name[:LONG_TEXT - 1].rstrip() + "…"


def _marks(screen: Screen) -> frozenset[str]:
    """What tells one screen from another: its words, without numbers, which change."""
    words = (re.sub(r"[\d.,:]+", "#", e.name) for e in screen.elements if e.name and len(e.name) <= LONG_TEXT and not e.is_field)
    return frozenset(words)


def _alike(a: frozenset[str], b: frozenset[str]) -> bool:
    return a == b or (bool(a | b) and len(a & b) / len(a | b) >= SAME_SCREEN)

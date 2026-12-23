"""Personas: the same flows, run on a phone set up the way a particular person uses it.

No AI model is involved. A persona is a set of phone settings, which are put back after its tests.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import yaml

from .android import BASE_DENSITY, ask, find_adb
from .iphone import languages as ios_languages
from .maestro import Device

COMMAND_TIMEOUT = 20
TEXT_SIZES = (0.8, 2.0)  # the range Android offers
SCREEN_SIDES = (240, 1400)
SMALL_PHONE = (360, 640)
DP_PIXELS = 2  # pixels per dp when a smaller screen is imitated
STATE_WARNING = ("Personas run one after another on the same phone. Unless each flow clears the app's data, a later persona may "
                 "start where the last one finished, so a fault seen by only one of them may not come from their settings.")
FIELDS = {"id", "name", "about", "text_size", "theme", "screen", "language"}
LANGUAGE = re.compile(r"[a-z]{2,3}(-[A-Za-z0-9]{2,8})*")
ID = re.compile(r"[a-z0-9][a-z0-9-]*")
# Apple's text size settings, with the size of body text in points. 17 is the default.
IOS_BODY = {
    "extra-small": 14, "small": 15, "medium": 16, "large": 17, "extra-large": 19, "extra-extra-large": 21,
    "extra-extra-extra-large": 23, "accessibility-medium": 28, "accessibility-large": 33,
}
IOS_DEFAULT_BODY = 17


class PersonaError(RuntimeError):
    """A persona that cannot be read, or whose settings the phone refused."""


@dataclass(frozen=True)
class Persona:
    id: str
    name: str
    about: str
    text_size: float = 1.0
    theme: str = "light"
    screen: tuple[int, int] | None = None  # in dp; None leaves the phone's own screen
    language: str | None = None  # such as ar or pt-BR; None leaves the app's own language

    @property
    def settings(self) -> str:
        size = f", {self.screen[0]} x {self.screen[1]} dp screen" if self.screen else ""
        language = f", language {self.language}" if self.language else ""
        return f"text size {self.text_size:g}, {self.theme} mode{size}{language}"

    def record(self) -> dict:
        return {"id": self.id, "name": self.name, "about": self.about, "settings": self.settings,
                "text_size": self.text_size, "language": self.language, "notes": []}


BUILT_IN = (
    Persona("alex", "Alex", "Uses normal text and light mode. The one to compare the others with."),
    Persona("margaret", "Margaret", "Has a small phone and reads with large text.", 1.3, "light", SMALL_PHONE),
    Persona("sam", "Sam", "Keeps the phone in dark mode.", 1.0, "dark"),
    Persona("joan", "Joan", "Has poor sight and uses very large text.", 2.0),
    Persona("layla", "Layla", "Reads Arabic, from right to left.", language="ar"),
    Persona("greta", "Greta", "Reads German, which has longer words.", language="de"),
)


def choose(names: list[str], file: Path | None = None) -> list[Persona]:
    """The personas asked for, in order. Those in the file replace built-in ones with the same id."""
    own = _read(file) if file else []
    known = {p.id: p for p in (*BUILT_IN, *own)}
    if not names:
        return own
    if "all" in names:
        # Most flows look for words in one language, so built-in personas with another have to be asked for by name.
        return [p for p in known.values() if not p.language or p in own]
    missing = [n for n in names if n not in known]
    if missing:
        raise PersonaError(f"No persona called {', '.join(missing)}. Choose from: {', '.join(known)}, all.")
    return [known[n] for n in dict.fromkeys(names)]


def _read(path: Path) -> list[Persona]:
    try:
        entries = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise PersonaError(f"Cannot read {path}: {error}") from error
    if not isinstance(entries, list) or not entries:
        raise PersonaError(f"{path} must be a list of personas.")
    personas = [_persona(entry, f"{path}, persona {number}") for number, entry in enumerate(entries, 1)]
    if len({p.id for p in personas}) < len(personas):
        raise PersonaError(f"{path}: two personas have the same id.")
    return personas


def _persona(entry: object, where: str) -> Persona:
    if not isinstance(entry, dict):
        raise PersonaError(f"{where}: expected fields such as id and text_size.")
    unknown = {str(k) for k in entry} - FIELDS
    if unknown:
        raise PersonaError(f"{where}: unknown field {', '.join(sorted(unknown))}.")
    key = entry.get("id")
    if not isinstance(key, str) or not ID.fullmatch(key) or key == "all":
        raise PersonaError(f"{where}: 'id' must be small letters, digits and hyphens, and not 'all'.")
    size, theme, screen = entry.get("text_size", 1.0), entry.get("theme", "light"), entry.get("screen")
    if type(size) not in (int, float) or not TEXT_SIZES[0] <= size <= TEXT_SIZES[1]:
        raise PersonaError(f"{where}: 'text_size' must be from {TEXT_SIZES[0]} to {TEXT_SIZES[1]}.")
    if theme not in ("light", "dark"):
        raise PersonaError(f"{where}: 'theme' must be light or dark.")
    if screen is not None and not (isinstance(screen, list) and len(screen) == 2 and all(
            type(v) is int and SCREEN_SIDES[0] <= v <= SCREEN_SIDES[1] for v in screen)):
        raise PersonaError(f"{where}: 'screen' must be [width, height] in dp, each from {SCREEN_SIDES[0]} to {SCREEN_SIDES[1]}.")
    language = entry.get("language")
    if language is not None and not (isinstance(language, str) and LANGUAGE.fullmatch(language)):
        raise PersonaError(f"{where}: 'language' must be a code such as ar or pt-BR.")
    return Persona(key, str(entry.get("name") or key.capitalize()), str(entry.get("about") or ""), float(size), theme,
                   tuple(screen) if screen else None, language)


@contextmanager
def applied(device: Device, persona: Persona, apps: Sequence[str] = ()) -> Iterator[list[str]]:
    """Sets the phone up for the persona and puts it back afterwards. Gives notes on anything left out."""
    if device.platform not in ("android", "ios"):
        raise PersonaError(f"Personas need an Android or iOS device, not {device.platform}.")
    read, change = (_android_now, _android_change) if device.platform == "android" else (_ios_now, _ios_change)
    before = read(device.id)
    languages, notes = _languages_now(device, persona, apps)
    before += languages
    try:
        notes = [*change(device.id, persona), *notes]
        if languages and device.platform == "ios":
            _run(["xcrun", "simctl", "spawn", device.id, "defaults", "write", "-g", "AppleLanguages", "-array", persona.language])
        elif languages:
            keep_language(device, persona, apps)
        yield notes
    finally:
        _put_back(before)


def _languages_now(device: Device, persona: Persona, apps: Sequence[str]) -> tuple[list[list[str]], list[str]]:
    """The commands that bring back each app's language, or a note if it cannot be changed."""
    if not persona.language:
        return [], []
    if device.platform == "ios":
        return _ios_languages_now(device.id)
    if not apps:
        return [], ["The language was not changed, because no flow gives the app's id."]
    back = []
    for app in apps:
        now = ask(device.id, "cmd", "locale", "get-app-locales", app) or ""
        listed = re.search(r"are \[(.*?)\]", now)
        if not listed:
            return [], [f"The language was not changed. The phone may be older than Android 13, or {app} is not installed."]
        back.append([*_shell(device.id), "cmd", "locale", "set-app-locales", app,
                     *(["--locales", listed[1].replace(" ", "")] if listed[1] else [])])
    return back, []


def _ios_languages_now(device_id: str) -> tuple[list[list[str]], list[str]]:
    now = ios_languages(device_id)
    if now is None:
        return [], ["The language was not changed, as ScreenProof can only do that on an iPhone simulator."]
    settings = ["xcrun", "simctl", "spawn", device_id, "defaults"]
    return [[*settings, *(["write", "-g", "AppleLanguages", "-array", *now] if now else ["delete", "-g", "AppleLanguages"])]], []


def keep_language(device: Device, persona: Persona, apps: Sequence[str]) -> bool:
    """Sets the persona's language where it is missing, as clearing an app's data also clears its language."""
    if not persona.language or device.platform != "android":
        return False  # an iPhone simulator has one language for all its apps, and clearing an app's data leaves it
    changed = False
    for app in apps:
        listed = re.search(r"are \[(.*?)\]", ask(device.id, "cmd", "locale", "get-app-locales", app) or "")
        if listed and listed[1].casefold() != persona.language.casefold():
            _run([*_shell(device.id), "cmd", "locale", "set-app-locales", app, "--locales", persona.language])
            changed = True
    return changed


def _put_back(commands: list[list[str]]) -> None:
    """Tries every command, so that one refusal does not leave the rest of the phone changed."""
    failed = []
    for command in commands:
        try:
            _run(command)
        except PersonaError:
            failed.append(" ".join(command))
    if failed:
        raise PersonaError("The phone's settings could not all be put back. Run: " + "; ".join(failed))


def _android_now(device_id: str) -> list[list[str]]:
    """The commands that bring back the settings the phone has now."""
    shell = _shell(device_id)
    font = _run([*shell, "settings", "get", "system", "font_scale"]).strip()
    night = re.search(r"Night mode:\s*(\w+)", _run([*shell, "cmd", "uimode", "night"]))
    size = re.search(r"Override size:\s*(\d+x\d+)", _run([*shell, "wm", "size"]))
    density = re.search(r"Override density:\s*(\d+)", _run([*shell, "wm", "density"]))
    font_back = ["delete", "system", "font_scale"] if font in ("", "null") else ["put", "system", "font_scale", font]
    return [
        [*shell, "wm", "size", size[1] if size else "reset"],
        [*shell, "wm", "density", density[1] if density else "reset"],
        [*shell, "settings", *font_back],
        [*shell, "cmd", "uimode", "night", night[1] if night else "no"],
    ]


def _android_change(device_id: str, persona: Persona) -> list[str]:
    shell = _shell(device_id)
    if persona.screen:
        width, height = (v * DP_PIXELS for v in persona.screen)
        _run([*shell, "wm", "size", f"{width}x{height}"])
        _run([*shell, "wm", "density", str(BASE_DENSITY * DP_PIXELS)])
    _run([*shell, "settings", "put", "system", "font_scale", f"{persona.text_size:g}"])
    _run([*shell, "cmd", "uimode", "night", "yes" if persona.theme == "dark" else "no"])
    return []


def _ios_now(device_id: str) -> list[list[str]]:
    ui = _simctl(device_id)
    back = [[*ui, option, _run([*ui, option]).strip()] for option in ("content_size", "appearance")]
    if any(command[-1] in ("", "unknown", "unsupported") for command in back):
        raise PersonaError("This simulator does not support changing text size and dark mode.")
    return back


def _ios_change(device_id: str, persona: Persona) -> list[str]:
    ui = _simctl(device_id)
    _run([*ui, "content_size", ios_text_size(persona.text_size)])
    _run([*ui, "appearance", persona.theme])
    if persona.screen:
        return ["The small screen was not used, because a simulator's screen cannot be changed. "
                "Run on a smaller simulator to test it."]
    return []


def ios_text_size(scale: float) -> str:
    return min(IOS_BODY, key=lambda name: abs(IOS_BODY[name] / IOS_DEFAULT_BODY - scale))


def _shell(device_id: str) -> list[str]:
    adb = find_adb()
    if not adb:
        raise PersonaError("Personas on Android need adb, which was not found.")
    return [adb, "-s", device_id, "shell"]


def _simctl(device_id: str) -> list[str]:
    return ["xcrun", "simctl", "ui", device_id]


def _run(command: list[str]) -> str:
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=COMMAND_TIMEOUT, check=True).stdout
    except subprocess.CalledProcessError as error:
        raise PersonaError(f"The phone refused a setting: {(error.stderr or error.stdout).strip()[:200]}") from error
    except (OSError, subprocess.SubprocessError) as error:
        raise PersonaError(f"Could not change the phone's settings: {error}") from error


def seen_as(finding: dict, results: dict) -> str:
    """Which personas met a fault, or nothing when the run had none."""
    people = results.get("personas", [])
    seen = [p for p in people if p["id"] in finding.get("seen_by", {})]
    if not seen:
        return ""
    # The same fault has other words in another language and is listed apart, so it cannot be said to be missing there.
    languages = {p.get("language") for p in seen}
    others = [p["name"] for p in people if p not in seen and p.get("language") in languages]
    return f"Seen as {', '.join(p['name'] for p in seen)}." + (f" Not seen as {', '.join(others)}." if others else "")


def screen_of(finding: dict, persona_id: str) -> str | None:
    return finding.get("seen_by", {}).get(persona_id, {}).get("screen")

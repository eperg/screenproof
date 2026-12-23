"""Facts about an iPhone simulator that Maestro does not give.

Maestro lists what is on an iPhone's screen, but not which items are buttons. The driver it runs in the simulator does know,
and answers on this computer only. Everything here gives None when it cannot be asked, as on a real iPhone.
"""

from __future__ import annotations

import http.client
import json
import os
import plistlib
import re
import subprocess
import time
import urllib.request
from pathlib import Path

from .screen import Box, box_of

TIMEOUT = 15
DRIVER = "maestro-driver"
# Kinds of item, as Apple numbers them in XCUIElement.ElementType.
OTHER, KEYBOARD, CELL = 1, 19, 75
FIELDS = {45: "SearchField", 49: "TextField", 50: "SecureTextField", 52: "TextView"}
BUTTONS = {9: "Button", 10: "RadioButton", 12: "CheckBox", 14: "PopUpButton", 16: "MenuButton", 17: "ToolbarButton", 40: "Switch",
           41: "Toggle", 42: "Link", 54: "MenuItem", CELL: "Cell"}
SCROLLS = {26: "Table", 32: "CollectionView", 46: "ScrollView"}
NAVIGATION_BAR, OVER_THE_PAGE = "NavigationBar", ("Sheet", "Alert")
KINDS = {**FIELDS, **BUTTONS, **SCROLLS, 5: "Sheet", 7: "Alert", 21: NAVIGATION_BAR}
KEYBOARD_PARTS = ("inputView", "SystemInputAssistantView")
BACK_BUTTON = "BackButton"
CRASH_WAIT = 4.0
BAR_THICKNESS = 31  # points
BAR_TO_EDGE = 8
# Nothing on this computer should be asked through a proxy.
_open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
_drivers: dict[str, tuple[int, int]] = {}  # process and port of each simulator's driver


def simctl(device_id: str, *words: str) -> str | None:
    """What a command inside the simulator answers, or None if it cannot be run."""
    return _out(["xcrun", "simctl", "spawn", device_id, *words])


def _out(command: list[str]) -> str | None:
    try:
        return subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=TIMEOUT, check=True).stdout
    except (subprocess.SubprocessError, OSError):
        return None


def _process(device_id: str, name: str) -> str | None:
    """The process number of an app that is running in the simulator, '' if it is not, or None if that cannot be told."""
    listed = simctl(device_id, "launchctl", "list")
    if listed is None:
        return None
    found = re.search(rf"^(\d+)\s+\S+\s+UIKitApplication:{name}\[", listed, re.M)
    return found[1] if found else ""


def _driver(device_id: str) -> tuple[int, int] | None:
    known = _drivers.get(device_id)
    if known and _is_alive(known[0]):  # once it has stopped, another simulator's driver may be given its port
        return known
    process = _process(device_id, rf"[\w.-]*{DRIVER}[\w.-]*")
    listening = _out(["lsof", "-nP", "-a", "-p", process, "-iTCP", "-sTCP:LISTEN"]) if process else None
    found = re.search(r":(\d+) \(LISTEN\)", listening or "")
    return (int(process), int(found[1])) if process and found else None


def _is_alive(process: int) -> bool:
    try:
        os.kill(process, 0)  # sends nothing, and only asks whether it is there
    except OSError:
        return False
    return True


def _ask_driver(device_id: str, question: str, body: dict) -> dict | None:
    for _ in range(2):  # the driver may have started again on another port
        driver = _driver(device_id)
        if driver is None:
            return None
        request = urllib.request.Request(f"http://127.0.0.1:{driver[1]}/{question}", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
        try:
            with _open(request, timeout=TIMEOUT) as answer:
                found = json.loads(answer.read())
            _drivers[device_id] = driver
            return found if isinstance(found, dict) else None
        except (OSError, ValueError, http.client.HTTPException):
            _drivers.pop(device_id, None)
    return None


def items(device_id: str) -> list[dict] | None:
    """Every item on the screen, in order, each with its kind, words and place."""
    answer = _ask_driver(device_id, "viewHierarchy", {"appIds": [], "excludeKeyboardElements": False})
    root = (answer or {}).get("axElement")
    if not isinstance(root, dict):
        return None
    found: list[dict] = []

    def walk(item: dict) -> None:
        found.append(item)
        for child in item.get("children") or []:
            walk(child)

    walk(root)
    return found


def with_kinds(tree: dict, known: list[dict] | None) -> dict:
    """Maestro's tree with what the driver knows added: buttons, fields, scrolling areas and the top of the keyboard.

    The two are read a moment apart. An item that is not in both, in the same place, stays without a kind and is not tapped.
    """
    if known is None:
        return tree
    kinds: dict[tuple, list[int]] = {}
    for item in known:
        kinds.setdefault(_key(item), []).append(int(item.get("elementType") or 0))
    elements = [m for n in tree.get("elements", []) if (m := _marked(n, kinds, None))]
    return {**tree, "keyboard_top": _keyboard_top(known), "elements": elements}


def _key(item: dict) -> tuple:
    frame = item.get("frame") or {}
    x, y, width, height = (float(frame.get(k) or 0) for k in ("X", "Y", "Width", "Height"))
    return f"[{int(x)},{int(y)}][{int(x + width)},{int(y + height)}]", item.get("label") or "", item.get("identifier") or ""


def _marked(node: dict, kinds: dict[tuple, list[int]], area: Box | None) -> dict | None:
    """The item and those inside it with their kinds, or None for a scroll bar, which comes and goes by itself."""
    same = kinds.get((node.get("b", ""), node.get("a11y") or "", node.get("rid") or ""))
    kind = same.pop(0) if same else 0  # both lists run in the same order
    box = box_of(node)
    if kind == OTHER and area and box and _is_scroll_bar(node, box, area):
        return None
    children = [m for c in node.get("c", []) if (m := _marked(c, kinds, box if kind in SCROLLS else None))]
    marked = {**{k: v for k, v in node.items() if k != "c"}, **({"c": children} if children else {})}
    if kind in KINDS:
        marked["cls"] = KINDS[kind]
    if kind in SCROLLS:
        marked["scroll"] = True
    is_button = kind in BUTTONS and not (kind == CELL and _has_button(children))
    # Apps made with React Native often give a button its words but no kind.
    is_plain = kind == OTHER and bool(node.get("a11y")) and not _has_button(children)
    if kind in FIELDS or is_button or is_plain:
        marked["clickable"] = True
    return marked


def _is_scroll_bar(node: dict, box: Box, area: Box) -> bool:
    """A thin strip along the edge of the scrolling area it sits in, with a percentage. Its name is in the phone's language."""
    if not str(node.get("val", "")).strip(" \u061c\u200f\u200e").endswith(("%", "٪")):
        return False
    # In a language read from right to left, the bar lies across the left edge.
    is_upright = box.width <= BAR_THICKNESS and min(abs(area.x2 - box.x2), abs(box.x2 - area.x1)) <= BAR_TO_EDGE
    return is_upright or (box.height <= BAR_THICKNESS and abs(area.y2 - box.y2) <= BAR_TO_EDGE)


def _has_button(nodes: list[dict]) -> bool:
    return any(n.get("clickable") or _has_button(n.get("c", [])) for n in nodes)


def _keyboard_top(known: list[dict]) -> float | None:
    def top(item: dict) -> float:
        return float((item.get("frame") or {}).get("Y") or 0)

    keys = [top(i) for i in known if i.get("elementType") == KEYBOARD and float((i.get("frame") or {}).get("Height") or 0) > 0]
    if not keys:
        return None
    above = [top(i) for i in known if i.get("identifier") in KEYBOARD_PARTS and 0 < top(i) < min(keys)]
    return min([*keys, *above])


def is_in_front(device_id: str, app: str) -> bool | None:
    answer = _ask_driver(device_id, "runningApp", {"appIds": [app]})
    return None if answer is None else answer.get("runningAppBundleId") == app


def has_closed(device_id: str, app: str) -> bool:
    """Whether an app that is no longer in front has stopped. It is given a moment, as closing is not instant."""
    until = time.monotonic() + CRASH_WAIT
    while True:
        if _process(device_id, re.escape(app)) == "":
            return True
        if time.monotonic() >= until:
            return False
        time.sleep(0.3)


def languages(device_id: str) -> list[str] | None:
    """The simulator's languages, first choice first. An empty list means none was ever set, and None means no answer."""
    listed = simctl(device_id, "defaults", "read", "-g", "AppleLanguages")
    if listed is None:  # never set, or not answered? The full list of settings tells them apart
        everything = simctl(device_id, "defaults", "read", "-g")
        return [] if everything is not None and "AppleLanguages" not in everything else None
    return re.findall(r"[A-Za-z][\w-]*", listed)


def language(device_id: str, app: str) -> str | None:
    """The language an app is shown in: its own setting, or else the simulator's."""
    folder = (_out(["xcrun", "simctl", "get_app_container", device_id, app, "data"]) or "").strip()
    try:
        with open(Path(folder) / "Library/Preferences" / f"{app}.plist", "rb") as file:
            own = plistlib.load(file).get("AppleLanguages") if folder else None
    except (OSError, plistlib.InvalidFileException, ValueError):
        own = None
    chosen = own if isinstance(own, list) and own else languages(device_id)
    return str(chosen[0]) if chosen else None

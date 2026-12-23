"""Facts about an Android phone that Maestro does not give, read with adb."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

TIMEOUT = 15
BASE_DENSITY = 160
OWN_WINDOWS = ("PopupWindow:", "DropDown:", "Pop-Up Window")


def find_adb() -> str | None:
    """adb from the PATH, or from the usual Android SDK folders."""
    folders = [os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT"),
               Path.home() / "Library/Android/sdk", Path.home() / "Android/Sdk"]
    places = [str(Path(f) / "platform-tools") for f in folders if f]
    return shutil.which("adb") or shutil.which("adb", path=os.pathsep.join(places))


def ask(device_id: str, *words: str) -> str | None:
    """What the phone answers, or None if it cannot be asked."""
    adb = find_adb()
    if not adb:
        return None
    try:
        return subprocess.run([adb, "-s", device_id, "shell", *words], capture_output=True, text=True, errors="replace",
                              timeout=TIMEOUT, check=True).stdout
    except (subprocess.SubprocessError, OSError):
        return None


def density(device_id: str) -> float | None:
    """Pixels per dp."""
    values = re.findall(r"density:\s*(\d+)", ask(device_id, "wm", "density") or "")
    return int(values[-1]) / BASE_DENSITY if values else None


def keyboard_top(device_id: str) -> float | None:
    """Where the on-screen keyboard starts, in pixels from the top, or None if it is closed."""
    if "mInputShown=true" not in (ask(device_id, "dumpsys", "input_method") or ""):
        return None
    window = ask(device_id, "dumpsys", "window", "InputMethod") or ""
    region = re.search(r"touchable region=SkRegion\(\((-?\d+),(-?\d+),(-?\d+),(-?\d+)\)", window)
    return float(region[2]) if region and int(region[2]) > 0 else None


def app_in_front(device_id: str) -> str | None:
    """The package of the app in use, or None if that cannot be told."""
    text = ask(device_id, "dumpsys", "window") or ""
    focus = re.search(r"mCurrentFocus=Window\{\S+ \S+ ([^}]*)\}", text)
    # A menu or a list of choices is a window of its own with no app in its name, so the app under it is asked for.
    if focus and not focus[1].startswith(OWN_WINDOWS):
        return focus[1].split("/")[0].strip()
    under = re.search(r"mFocusedApp=.*? ([\w.]+)/", text)
    return under[1] if under else None


def crashes(device_id: str, app: str) -> int | None:
    """How many crashes of the app the phone still remembers, or None if it did not answer."""
    text = ask(device_id, "logcat", "-b", "crash", "-d")
    if text is None:
        return None
    name = re.escape(app)
    return len(re.findall(rf"Process: {name}(?![.\w])|>>> {name} <<<", text))


def language(device_id: str, app: str) -> str | None:
    """The language an app is shown in: its own setting, or else the phone's."""
    own = re.search(r"are \[([\w-]+)", ask(device_id, "cmd", "locale", "get-app-locales", app) or "")
    if own:
        return own[1]
    phone = (ask(device_id, "settings", "get", "system", "system_locales") or "").strip()
    first = re.match(r"[A-Za-z]{2,3}(-\w+)*", phone) if phone != "null" else None
    return first[0] if first else (ask(device_id, "getprop", "ro.product.locale") or "").strip() or None

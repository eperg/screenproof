"""Looks at the browser Maestro started for a web test: how wide it is, and whether a stranger's page has appeared in it.

Maestro follows the newest page in its browser. If something else on the computer opens a page there,
Maestro would carry on with that page, and it must not end up in a report.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path

import websocket

TIMEOUT = 5
PROFILE = re.compile(r"--user-data-dir=(\S+)")


class StrayPage(RuntimeError):
    """A page the site under test did not open."""


@dataclass(frozen=True)
class Process:
    pid: int
    parent: int
    command: str


def descendants(pid: int) -> list[Process]:
    """Every process started by this one, or an empty list where `ps` is not available."""
    try:
        listing = subprocess.run(["ps", "-axww", "-o", "pid=,ppid=,command="],
                                 capture_output=True, text=True, timeout=TIMEOUT, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    rows = [line.split(None, 2) for line in listing.splitlines()]
    processes = [Process(int(r[0]), int(r[1]), r[2]) for r in rows if len(r) == 3]
    found, parents = [], {pid}
    while parents:
        children = [p for p in processes if p.parent in parents]
        found += children
        parents = {p.pid for p in children}
    return found


def stop(processes: list[Process]) -> None:
    for process in processes:
        try:
            os.kill(process.pid, signal.SIGTERM)
        except OSError:
            continue


class Browser:
    """The test browser of one Maestro process."""

    def __init__(self, maestro_pid: int):
        self._maestro_pid = maestro_pid
        self._address: tuple[str, str] | None = None
        self._pages: list[str] = []

    def window_width(self) -> float | None:
        """The width of the page Maestro is using, or None if the browser cannot be asked.

        Raises StrayPage if a page has appeared that the site under test did not open.
        """
        page = self.page()
        try:
            answer = _ask(page, "Runtime.evaluate", {"expression": "window.innerWidth"}) if page else {}
            return float(answer["result"]["value"]) or None
        except (OSError, websocket.WebSocketException, KeyError, ValueError, TypeError):
            return None

    def page(self) -> str | None:
        """Where the page Maestro is using can be asked, or None. Raises StrayPage as above."""
        address = self._find()
        if address is None:
            return None
        port, path = address
        try:
            self._note(self._open_pages(port, path))
        except (OSError, websocket.WebSocketException, KeyError, ValueError, TypeError):
            return None
        return f"ws://127.0.0.1:{port}/devtools/page/{self._pages[-1]}" if self._pages else None

    def address(self) -> str:
        """Where the browser itself can be asked."""
        found = self._find()
        if found is None:
            raise OSError("The browser has closed.")
        return f"ws://127.0.0.1:{found[0]}{found[1]}"

    @staticmethod
    def _open_pages(port: str, path: str) -> list[dict]:
        answer = _ask(f"ws://127.0.0.1:{port}{path}", "Target.getTargets", {})
        return [t for t in answer["targetInfos"] if t["type"] == "page"]

    def _note(self, targets: list[dict]) -> None:
        new = [t for t in targets if t["targetId"] not in self._pages]
        if self._pages and any(not t.get("openerId") for t in new):
            raise StrayPage("Another page opened in the test browser, so the run was stopped before taking a picture of it. "
                            "Leave the test browser alone while web tests run, then try again.")
        still_open = {t["targetId"] for t in targets}
        self._pages = [p for p in self._pages if p in still_open] + [t["targetId"] for t in new]

    def _find(self) -> tuple[str, str] | None:
        if self._address is None:
            folders = (m.group(1) for p in descendants(self._maestro_pid) if (m := PROFILE.search(p.command)))
            for folder in folders:
                try:
                    port, path = (Path(folder) / "DevToolsActivePort").read_text().split()
                except (OSError, ValueError):
                    continue
                self._address = port, path
                break
        return self._address


def _ask(url: str, method: str, params: dict) -> dict:
    connection = websocket.create_connection(url, timeout=TIMEOUT, suppress_origin=True)
    try:
        connection.send(json.dumps({"id": 1, "method": method, "params": params}))
        while True:
            message = json.loads(connection.recv())
            if message.get("id") == 1:
                return message["result"]
    finally:
        connection.close()

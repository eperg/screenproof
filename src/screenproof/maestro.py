"""Talks to one long-lived Maestro process, so every step reuses the same device session."""

from __future__ import annotations

import base64
import json
import queue
import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path

from . import browser

PROTOCOL_VERSION = "2024-11-05"
CALL_TIMEOUT = 600
CLOSE_TIMEOUT = 20
START_TIMEOUT = 90
WEB_DEVICE = "chromium"


class MaestroError(RuntimeError):
    """Maestro is missing, stopped, or gave an answer we cannot use."""


@dataclass(frozen=True)
class Device:
    id: str
    name: str
    platform: str


@dataclass(frozen=True)
class StepOutcome:
    ok: bool
    message: str


class Maestro:
    """A client for `maestro mcp`. Use it as a context manager."""

    def __init__(self, log_path: Path, binary: str | None = None):
        found = binary or shutil.which("maestro")
        if not found:
            raise MaestroError("Maestro is not installed. See https://docs.maestro.dev/getting-started/installing-maestro")
        self._log = open(log_path, "w", encoding="utf-8")
        self._process = subprocess.Popen(
            [found, "mcp", "--no-viewer"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._log, text=True, encoding="utf-8",
        )
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._next_id = 0
        threading.Thread(target=self._read, daemon=True).start()
        try:
            self._request("initialize", {
                "protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                "clientInfo": {"name": "screenproof", "version": "0"},
            }, START_TIMEOUT)
            self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except BaseException:
            self.close()
            raise

    def __enter__(self) -> Maestro:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def close(self) -> None:
        """Lets Maestro shut down by itself, as it leaves its browser open if it is killed."""
        if self._process.poll() is None:
            started = browser.descendants(self._process.pid)
            try:
                self._process.stdin.close()
                self._process.wait(CLOSE_TIMEOUT)
            except (OSError, subprocess.TimeoutExpired):
                self._process.kill()
                self._process.wait()
                browser.stop(started)
        self._log.close()

    @property
    def pid(self) -> int:
        return self._process.pid

    def devices(self) -> list[Device]:
        """Devices that are switched on now."""
        for text in self._texts(self._call("list_devices", {})):
            try:
                listed = json.loads(text)["devices"]
            except (ValueError, KeyError, TypeError):
                continue
            return [Device(d["device_id"], d.get("name", d["device_id"]), d.get("platform", ""))
                    for d in listed if d.get("connected")]
        raise MaestroError("Maestro did not return a list of devices.")

    def run(self, device_id: str, yaml_text: str, env: dict[str, str]) -> StepOutcome:
        arguments: dict = {"device_id": device_id, "yaml": yaml_text}
        if env:
            arguments = {**arguments, "env": env}
        result = self._call("run", arguments)
        message = "\n".join(self._texts(result))
        if result.get("isError"):
            return StepOutcome(False, message)
        try:
            return StepOutcome(bool(json.loads(message).get("success")), message)
        except ValueError:
            return StepOutcome(False, message or "Maestro gave no result.")

    def inspect(self, device_id: str) -> dict:
        result = self._call("inspect_screen", {"device_id": device_id})
        for text in self._texts(result):
            try:
                tree = json.loads(text)
            except ValueError:
                continue
            if "elements" in tree:
                return tree
        raise MaestroError("Maestro could not read the screen: " + " ".join(self._texts(result))[:300])

    def screenshot(self, device_id: str) -> bytes:
        result = self._call("take_screenshot", {"device_id": device_id})
        for part in result.get("content", []):
            if part.get("type") == "image":
                return base64.b64decode(part["data"])
        raise MaestroError("Maestro could not take a screenshot: " + " ".join(self._texts(result))[:300])

    @staticmethod
    def _texts(result: dict) -> list[str]:
        return [p["text"] for p in result.get("content", []) if p.get("type") == "text"]

    def _call(self, tool: str, arguments: dict) -> dict:
        return self._request("tools/call", {"name": tool, "arguments": arguments}, CALL_TIMEOUT)

    def _send(self, message: dict) -> None:
        try:
            self._process.stdin.write(json.dumps(message) + "\n")
            self._process.stdin.flush()
        except (BrokenPipeError, ValueError, OSError) as error:
            raise MaestroError("Maestro stopped unexpectedly. See maestro.log in the results folder.") from error

    def _request(self, method: str, params: dict, timeout: float) -> dict:
        self._next_id += 1
        self._send({"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params})
        while True:
            try:
                line = self._lines.get(timeout=timeout)
            except queue.Empty as error:
                raise MaestroError(f"Maestro did not answer within {timeout:.0f} seconds.") from error
            if line is None:
                raise MaestroError("Maestro stopped unexpectedly. See maestro.log in the results folder.")
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if message.get("id") != self._next_id:
                continue
            if "error" in message:
                raise MaestroError(str(message["error"].get("message", message["error"])))
            return message.get("result", {})

    def _read(self) -> None:
        for line in self._process.stdout:
            self._lines.put(line)
        self._lines.put(None)

"""Runs flows step by step, keeps each new screen, and checks it."""

from __future__ import annotations

import hashlib
import io
import json
import re
import subprocess
import time
from collections.abc import Callable, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PIL import Image

from . import __version__, checks
from . import screen as screens
from .browser import Browser, StrayPage
from .flows import Flow
from .maestro import WEB_DEVICE, Device, Maestro, MaestroError
from .personas import Persona, PersonaError, applied, find_adb

SETTLE_TRIES = 12
SETTLE_PAUSE = 0.4
MIN_SECRET_LENGTH = 3
DEDUPE_GRID = 24


@dataclass(frozen=True)
class Options:
    out: Path
    env: dict[str, str]
    app_name: str


class Redactor:
    """Removes the values of variables, and text the flows type, from anything we write down."""

    def __init__(self, values: list[str]):
        self._secrets = sorted({v for v in values if len(v) >= MIN_SECRET_LENGTH}, key=len, reverse=True)

    def __call__(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "***")
        return text


def choose_device(devices: list[Device], wanted: str | None, platform: str | None) -> Device:
    matches = [d for d in devices if (not wanted or d.id == wanted) and (not platform or d.platform == platform)
               and d.id != WEB_DEVICE]
    if len(matches) == 1:
        return matches[0]
    listed = "\n".join(f"  {d.id}  ({d.platform}, {d.name})" for d in devices) or "  none"
    if not matches:
        raise MaestroError(f"No matching device is switched on. Start an emulator or simulator first.\nSwitched on:\n{listed}")
    raise MaestroError(f"More than one device is switched on. Choose one with --device.\nSwitched on:\n{listed}")


def run(maestro: Maestro, flows: list[Flow], device: Device | None, options: Options,
        say: Callable[[str], None], personas: Sequence[Persona] = ()) -> dict:
    """Runs every flow and returns the results, which are also written to results.json."""
    recorder = _Recorder(maestro, options)
    started = time.time()
    tests, stopped, records = [], None, []
    for persona, batch in _rounds(flows, personas):
        record = persona.record() if persona else None
        done, stopped, notes = _run_round(recorder, persona, batch, device, say, stopped)
        tests += done
        if record:
            records.append({**record, "notes": notes})
    results = {
        "tool": f"ScreenProof {__version__}",
        "app": options.app_name,
        "date": datetime.now().astimezone().isoformat(timespec="seconds"),
        "seconds": round(time.time() - started),
        "devices": sorted({t["device"] for t in tests}),
        "stopped": stopped,
        "personas": records,
        "web_width_estimated": recorder.web_width_estimated,
        "tests": tests,
        "screens": recorder.screens,
        "findings": recorder.findings,
    }
    write_results(options.out, results)
    return results


def _rounds(flows: list[Flow], personas: Sequence[Persona]) -> list[tuple[Persona | None, list[Flow]]]:
    """Web flows run once, as a persona's settings are those of a phone."""
    if not personas:
        return [(None, flows)]
    web, phone = [f for f in flows if f.is_web], [f for f in flows if not f.is_web]
    return ([(None, web)] if web else []) + ([(p, phone) for p in personas] if phone else [])


def _run_round(recorder: _Recorder, persona: Persona | None, flows: list[Flow], device: Device | None,
               say: Callable[[str], None], stopped: str | None) -> tuple[list[dict], str | None, list[str]]:
    """The tests of one persona, the reason to stop the run if there is one, and notes on the settings."""
    tests, notes = [], []
    recorder.start(persona)
    if not stopped:
        try:
            if persona:
                say(f"\nAs {persona.name}: {persona.settings}")
            with applied(device, persona) if persona else nullcontext([]) as notes:
                for flow in flows:
                    test, stopped = recorder.run_flow(flow, device, say)
                    tests.append(test)
                    if stopped:
                        break
        except PersonaError as error:
            stopped = f"{stopped} {error}" if stopped else str(error)
            say(f"  STOP  {error}")
    tests += [_not_run(f, device) for f in flows[len(tests):]]
    return [{**t, "persona": persona.id if persona else None} for t in tests], stopped, notes


def write_results(folder: Path, results: dict) -> None:
    (folder / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")


class _Recorder:
    def __init__(self, maestro: Maestro, options: Options):
        self.screens: list[dict] = []
        self.findings: list[dict] = []
        self._maestro = maestro
        self._options = options
        self._clean = Redactor(list(options.env.values()))
        self._browser = Browser(maestro.pid)
        self.web_width_estimated = False
        self._by_look: dict[str, str] = {}
        self._by_issue: dict[tuple, int] = {}
        self._densities: dict[str, float | None] = {}
        self._persona: str | None = None
        self._same: list[tuple] = []  # what makes each finding the same fault for another persona
        (options.out / "screens").mkdir(parents=True, exist_ok=True)

    def start(self, persona: Persona | None) -> None:
        """Forgets what was seen of the last persona's screens, as this one's have other sizes and colours."""
        self._persona = persona.id if persona else None
        self._by_look, self._by_issue, self._densities = {}, {}, {}

    def run_flow(self, flow: Flow, device: Device | None, say: Callable[[str], None]) -> tuple[dict, str | None]:
        """The result of one flow, and the reason the whole run must stop, if there is one."""
        self._clean = Redactor([*self._options.env.values(), *flow.typed])
        target = Device(WEB_DEVICE, "Chromium", "web") if flow.is_web else device
        if target is None:
            raise MaestroError(f"{flow.path.name} needs a phone, but no device was chosen.")
        say(f"\n{flow.name}  [{target.platform}]")
        started, steps, failure, stopped = time.time(), [], None, None
        for step in flow.steps:
            label = self._clean(step.label)
            try:
                outcome = self._maestro.run(target.id, step.yaml_text, self._options.env) if step.yaml_text else None
                ok = outcome is None or outcome.ok
                screen_id = self._capture(target, flow, label)
            except (MaestroError, StrayPage) as error:
                failure = stopped = _short(self._clean(str(error)))
                steps.append({"label": label, "ok": False, "screen": None})
                say(f"  STOP  {label}\n        {failure}")
                self._add_failure(flow, label, failure, None)
                break
            steps.append({"label": label, "ok": ok, "screen": screen_id})
            say(f"  {'ok  ' if ok else 'FAIL'}  {label}")
            if not ok:
                failure = _short(self._clean(outcome.message))
                say(f"        {failure}")
                self._add_failure(flow, label, failure, screen_id)
                break
        return _test(flow, target, steps, failure, round(time.time() - started)), stopped

    def _capture(self, device: Device, flow: Flow, label: str) -> str:
        is_web = device.id == WEB_DEVICE
        window_width = self._browser.window_width() if is_web else None
        tree, picture = self._settled(device)
        if is_web:
            window_width = self._browser.window_width() or window_width
            self.web_width_estimated = self.web_width_estimated or window_width is None
        look = hashlib.sha256((device.id + json.dumps(tree, sort_keys=True)).encode()).hexdigest()
        if look in self._by_look:
            return self._by_look[look]
        image = Image.open(io.BytesIO(picture)).convert("RGB")
        screen_id = f"s{len(self.screens) + 1:03d}"
        image.save(self._options.out / "screens" / f"{screen_id}.png")
        parsed = screens.parse(tree, is_web, image.size, window_width)
        self.screens.append({"id": screen_id, "file": f"screens/{screen_id}.png", "test": flow.name, "step": label,
                             "persona": self._persona, "platform": parsed.platform, "width": image.width, "height": image.height})
        for finding in checks.check_screen(parsed, image, self._density(device)):
            self._add(finding, screen_id, flow.name)
        self._by_look[look] = screen_id
        return screen_id

    def _settled(self, device: Device) -> tuple[dict, bytes]:
        """The screen and its picture, once two readings in a row agree."""
        before = self._maestro.inspect(device.id)
        picture = b""
        for _ in range(SETTLE_TRIES):
            time.sleep(SETTLE_PAUSE)
            picture = self._maestro.screenshot(device.id)
            after = self._maestro.inspect(device.id)
            if after == before:
                break
            before = after
        return before, picture

    def _density(self, device: Device) -> float | None:
        if device.platform != "android":
            return None
        if device.id not in self._densities:
            self._densities[device.id] = android_density(device.id)
        return self._densities[device.id]

    def _add(self, finding: checks.Finding, screen_id: str, test: str) -> None:
        box = [round(v) for v in (finding.box.x1, finding.box.y1, finding.box.x2, finding.box.y2)]
        key = (finding.kind, finding.text, box[0] // DEDUPE_GRID, box[2] // DEDUPE_GRID)
        if key in self._by_issue:
            known = self.findings[self._by_issue[key]]
            place = known["seen_by"].get(self._persona, known)
            if screen_id not in place["also_on"] and screen_id != place["screen"]:
                place["also_on"].append(screen_id)
            return
        self._by_issue[key] = self._append(
            finding.kind, self._clean(finding.text), self._clean(finding.detail), screen_id, box, test)

    def _add_failure(self, flow: Flow, label: str, failure: str, screen_id: str | None) -> None:
        self._append("failed-step", f"{flow.name}: {label}", failure, screen_id, None, flow.name)

    def _append(self, kind: str, text: str, detail: str, screen_id: str | None, box: list[int] | None, test: str) -> int:
        """Adds a finding, or notes that this persona met it too. Returns its place in the list."""
        step = next((s["step"] for s in self.screens if s["id"] == screen_id), None) if not text else None
        same = (kind, text, test, step)
        also_on: list[str] = []
        seen = {self._persona: {"screen": screen_id, "box": box, "also_on": also_on}} if self._persona else {}
        for number, known in enumerate(self.findings):
            # Each earlier finding is matched once, so two faults that look alike stay two.
            if seen and self._same[number] == same and self._persona not in known["seen_by"]:
                known["seen_by"].update(seen)
                return number
        self._same.append(same)
        self.findings.append({
            "id": f"f{len(self.findings) + 1:03d}", "kind": kind, "title": checks.TITLES[kind],
            "severity": checks.SEVERITIES[kind], "text": text, "detail": detail,
            "screen": screen_id, "box": box, "also_on": also_on, "seen_by": seen, "source": "check",
        })
        return len(self.findings) - 1


def _test(flow: Flow, device: Device, steps: list[dict], failure: str | None, seconds: int) -> dict:
    return {"name": flow.name, "file": flow.path.name, "device": f"{device.name} ({device.platform})",
            "ok": failure is None, "failure": failure, "seconds": seconds,
            "steps": steps, "steps_total": len(flow.steps), "checked_every_step": flow.is_split}


def _not_run(flow: Flow, device: Device | None) -> dict:
    target = Device(WEB_DEVICE, "Chromium", "web") if flow.is_web or device is None else device
    return _test(flow, target, [], "Not run, because the run stopped before this test.", 0)


def _short(message: str) -> str:
    return re.sub(r"\s+", " ", message).replace("Failed to run flow: ", "").strip()[:300]


def android_density(device_id: str) -> float | None:
    """Pixels per dp from adb, or None if adb is not available."""
    adb = find_adb()
    if not adb:
        return None
    try:
        answer = subprocess.run([adb, "-s", device_id, "shell", "wm", "density"],
                                capture_output=True, text=True, timeout=10, check=True).stdout
    except (subprocess.SubprocessError, OSError):
        return None
    values = re.findall(r"density:\s*(\d+)", answer)
    return int(values[-1]) / 160 if values else None

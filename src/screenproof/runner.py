"""Runs flows step by step, keeps each new screen, and checks it."""

from __future__ import annotations

import hashlib
import io
import json
import re
import time
from collections.abc import Callable, Sequence
from contextlib import nullcontext
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from PIL import Image

from . import __version__, checks, compare, iphone
from . import screen as screens
from .android import density as android_density
from .android import keyboard_top
from .android import language as android_language
from .browser import Browser, StrayPage
from .channel import Fence
from .explore import BlankPage, Exploration, ExploreError, Explorer, IPhone, OutsideApp, Phone
from .flows import Flow
from .maestro import WEB_DEVICE, Device, Maestro, MaestroError
from .personas import Persona, PersonaError, applied, keep_language
from .web import Page, Website

FIRST_ERROR_STATUS = 400
MAY_BE_OURS = " ScreenProof had stopped a request or left out analytics on this page, which may be the cause."
SETTLE_TRIES = 12
SETTLE_PAUSE = 0.4
MIN_SECRET_LENGTH = 3
DEDUPE_GRID = 24


@dataclass(frozen=True)
class Options:
    out: Path
    env: dict[str, str]
    app_name: str
    values: Sequence[compare.Value] = ()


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


def run(maestro: Maestro, flows: Sequence[Flow | Exploration], device: Device | None, options: Options,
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
    notes = recorder.compare_screens(records)
    results = {
        "tool": f"ScreenProof {__version__}",
        "app": options.app_name,
        "date": datetime.now().astimezone().isoformat(timespec="seconds"),
        "seconds": round(time.time() - started),
        "devices": sorted({t["device"] for t in tests}),
        "stopped": stopped,
        "personas": records,
        "values": [v.name for v in options.values],
        "value_notes": notes,
        "web_width_estimated": recorder.web_width_estimated,
        "tests": tests,
        "screens": recorder.screens,
        "findings": recorder.findings,
    }
    write_results(options.out, results)
    return results


def _rounds(flows: Sequence[Flow | Exploration],
            personas: Sequence[Persona]) -> list[tuple[Persona | None, Sequence[Flow | Exploration]]]:
    return [(p, flows) for p in personas] or [(None, flows)]


def _run_round(recorder: _Recorder, persona: Persona | None, flows: Sequence[Flow | Exploration], device: Device | None,
               say: Callable[[str], None], stopped: str | None) -> tuple[list[dict], str | None, list[str]]:
    """The tests of one persona, the reason to stop the run if there is one, and notes on the settings."""
    tests, notes = [], []
    apps = tuple(dict.fromkeys(f.app_id for f in flows if f.app_id))
    recorder.start(persona, apps, [text for f in flows for text in f.typed])
    if not stopped:
        try:
            if persona:
                say(f"\nAs {persona.name}: {persona.settings}")
            needs_phone = persona and any(not f.is_web for f in flows)  # a browser is set up by itself, page by page
            with applied(device, persona, apps) if needs_phone else nullcontext([]) as notes:
                for flow in flows:
                    act = recorder.explore if isinstance(flow, Exploration) else recorder.run_flow
                    test, stopped = act(flow, device, say)
                    tests.append(test)
                    if stopped:
                        break
        except PersonaError as error:
            stopped = f"{stopped} {error}" if stopped else str(error)
            say(f"  STOP  {error}")
        finally:
            recorder.page.release()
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
        self.page = Page(maestro, self._browser)
        self.web_width_estimated = False
        self._by_look: dict[str, str] = {}
        self._by_issue: dict[tuple, int] = {}
        self._densities: dict[str, float | None] = {}
        self._persona: str | None = None
        self._person: Persona | None = None
        self._apps: Sequence[str] = ()
        self._typed: Sequence[str] = ()
        self._parsed: screens.Screen | None = None
        self._same: list[tuple] = []  # what makes each finding the same fault for another persona
        (options.out / "screens").mkdir(parents=True, exist_ok=True)

    def start(self, persona: Persona | None, apps: Sequence[str] = (), typed: Sequence[str] = ()) -> None:
        """Forgets what was seen of the last persona's screens, as this one's have other sizes and colours."""
        self._persona = persona.id if persona else None
        self._person, self._apps, self._typed = persona, apps, typed
        self._by_look, self._by_issue, self._densities = {}, {}, {}

    def run_flow(self, flow: Flow, device: Device | None, say: Callable[[str], None]) -> tuple[dict, str | None]:
        """The result of one flow, and the reason the whole run must stop, if there is one."""
        self._clean = Redactor([*self._options.env.values(), *self._typed, *flow.typed])
        target = Device(WEB_DEVICE, "Chromium", "web") if flow.is_web else device
        if target is None:
            raise MaestroError(f"{flow.path.name} needs a phone, but no device was chosen.")
        say(f"\n{flow.name}  [{target.platform}]")
        started, steps, failure, stopped = time.time(), [], None, None
        for number, step in enumerate(flow.steps):
            label = self._clean(step.label)
            try:
                if flow.is_web and self._person and not number:
                    self.page.prepare(self._person)
                outcome = self._maestro.run(target.id, step.yaml_text, self._options.env) if step.yaml_text else None
                ok = outcome is None or outcome.ok
                if self._person and self._person.language:
                    keep_language(target, self._person, self._apps)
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

    def explore(self, plan: Exploration, device: Device, say: Callable[[str], None]) -> tuple[dict, str | None]:
        """Opens every screen it can reach, and reports it like a test. It fails if the app closes unexpectedly."""
        self._clean = Redactor([*self._options.env.values(), *self._typed])
        device = Device(WEB_DEVICE, "Chromium", "web") if plan.is_web else device
        started, failure, stopped, why = time.time(), None, None, "It could not start."

        def look(label: str) -> tuple[str, screens.Screen]:
            if self._person and self._person.language and keep_language(device, self._person, self._apps):
                time.sleep(SETTLE_PAUSE)
            if plan.is_web and phone.is_blank():
                last = explorer.steps[-1]["screen"] if explorer.steps else None
                text = self._clean(label)
                self._add_once("broken-page", text, f"The page was empty after: {text}.", last, plan.name)
                raise BlankPage
            screen_id = self._capture(device, plan, self._clean(label), phone.is_in_app)
            return screen_id, phone.screen() if plan.is_web else self._parsed

        def peek() -> screens.Screen:
            if plan.is_web:
                return phone.screen()
            size = self.screens[-1]["width"], self.screens[-1]["height"]
            tree = self._read(device)
            return screens.parse(tree, False, size, None, _keyboard(device, tree))

        say(f"\n{plan.name}  [{device.platform}]")
        explorer, phone = None, None
        try:
            if plan.is_web:
                fence = Fence(plan.app, plan.lets_send, plan.safe_paths, plan.looks_only)
                self.page.prepare(self._person, fence)
                phone = Website(self.page, fence)
                phone.restart()
                language = phone.language()
            else:
                is_iphone = device.platform == "ios"
                phone = (IPhone if is_iphone else Phone)(self._maestro, device.id, plan.app)
                language = (iphone.language if is_iphone else android_language)(device.id, plan.app)
            plan.check_languages([language])
            explorer = Explorer(plan, phone, look, peek, lambda text: say(self._clean(text)))
            why = explorer.run()
        except (MaestroError, ExploreError, OutsideApp, StrayPage) as error:
            failure = stopped = _short(self._clean(str(error)))
            self._append("failed-step", plan.name, failure, None, None, plan.name)
            say(f"  STOP  {failure}")
        steps = [{**s, "label": self._clean(s["label"])} for s in explorer.steps] if explorer else []
        for label, screen_id in explorer.crashes if explorer else []:
            failure = failure or "The app closed unexpectedly. See the problems found."
            self._append("crash", self._clean(label), f"It closed after: {self._clean(label)}.", screen_id, None, plan.name)
        if not stopped:
            say(f"  {why}")
        test = _test(plan, device, steps, failure, round(time.time() - started))
        return {**test, "is_web": plan.is_web, "steps_total": len(steps), "explored": {
            "why_it_ended": why if not stopped else failure,
            "taps": explorer.taps if explorer else 0,
            "looks_only": plan.looks_only,
            "not_pressed": len(explorer.not_pressed) if explorer else 0,
            "left_alone": [self._clean(n) for n in explorer.left_alone] if explorer else [],
            "unnamed": len(explorer.unnamed) if explorer else 0,
            "covered": len(explorer.covered) if explorer else 0,
            "other_sites": len(explorer.other_sites) if explorer else 0,
            "unknown_languages": sorted(explorer.unknown_languages) if explorer else [],
            "refused": [self._clean(r) for r in phone.refused] if plan.is_web and phone else [],
            "refused_after": [self._clean(n) for n in phone.refused_after] if plan.is_web and phone else [],
            "opened_other_apps": [self._clean(n) for n in explorer.left_app] if explorer else [],
            "not_reached": explorer.not_reached if explorer else 0}}, stopped

    def compare_screens(self, personas: list[dict]) -> list[str]:
        """Adds what only shows when screens are compared, and returns notes on values that could not be."""
        differ, notes = compare.values_that_differ(self.screens, list(self._options.values))
        found = [*differ, *compare.text_that_stays_small(self._options.out, self.screens, personas),
                 *compare.text_not_translated(self.screens, personas, self._options.app_name)]
        for seen in found:
            self._persona = seen.screen["persona"]
            self._append(seen.kind, seen.text, seen.detail, seen.screen["id"], seen.box, seen.screen["test"])
        return notes

    def _capture(self, device: Device, flow: Flow | Exploration, label: str,
                 is_in_app: Callable[[], bool] | None = None) -> str:
        is_web = device.id == WEB_DEVICE
        window_width = self._browser.window_width() if is_web else None
        is_followed = is_web and self.page.follow()
        tree, picture = self._settled(device)
        if is_in_app and not is_in_app():  # asked after the picture, as an app can take a moment to open another
            raise OutsideApp
        if is_web:
            window_width = self._browser.window_width() or window_width
            self.web_width_estimated = self.web_width_estimated or window_width is None
        image = Image.open(io.BytesIO(picture)).convert("RGB")
        keyboard = _keyboard(device, tree)
        self._parsed = parsed = screens.parse(tree, is_web, image.size, window_width, keyboard)
        own = [replace(e, focused=False) for e in parsed.elements if not screens.is_ios_status(e, parsed)]
        shown = (device.id, keyboard, own)
        look = hashlib.sha256(repr(shown).encode()).hexdigest()
        if look in self._by_look:
            self._add_page_errors(self._by_look[look], flow.name)
            return self._by_look[look]
        screen_id = f"s{len(self.screens) + 1:03d}"
        image.save(self._options.out / "screens" / f"{screen_id}.png")
        scale = image.width / parsed.width if parsed.width else 1
        words = (self.page.words(scale) if is_followed else None) or checks.words_on(parsed, image.width)
        self.screens.append({"id": screen_id, "file": f"screens/{screen_id}.png", "test": flow.name, "step": label,
                             "persona": self._persona, "platform": parsed.platform, "width": image.width, "height": image.height,
                             "density": (self._density(device) or 1) * scale,  # pixels of the picture per dp
                             "texts": [{**{k: v for k, v in t.items() if k != "lines"}, "text": self._clean(t["text"])}
                                       for t in words]})
        found, self.screens[-1]["overlaps_unsure"] = checks.check_with_doubt(parsed, image, self._density(device))
        for finding in found:
            if not checks.is_running_text(finding, words):
                self._add(finding, screen_id, flow.name)
        if is_followed:
            self.screens[-1]["is_broken"] = self._add_broken(screen_id, flow.name, scale)
        self._add_page_errors(screen_id, flow.name)
        self._by_look[look] = screen_id
        return screen_id

    def _add_broken(self, screen_id: str, test: str, scale: float) -> bool:
        """Adds what did not load, and says whether the page itself is an error page."""
        found = self.page.broken()
        is_broken = found.get("status", 0) >= FIRST_ERROR_STATUS
        if is_broken:
            path = self._clean(found["path"])
            self._add_once("broken-page", path, f"The server answered {path} with error {found['status']}.", screen_id, test)
        for picture in found.get("pictures", []):
            name = picture["name"] or "A picture"
            self._add(checks.Finding("broken-image", name, f'"{name}" is missing or could not be loaded.',
                                     screens.Box(*picture["box"]).scaled(scale)), screen_id, test)
        return is_broken

    def _add_page_errors(self, screen_id: str, test: str) -> None:
        for error, may_be_ours in self.page.take_errors():
            message = _short(self._clean(error))
            detail = f"The browser reported: {message}." + (MAY_BE_OURS if may_be_ours else "")
            self._add_once("page-error", message, detail, screen_id, test)

    def _add_once(self, kind: str, text: str, detail: str, screen_id: str | None, test: str) -> None:
        """A fault of the whole page, which is reported on the first screen that shows it."""
        if (kind, text) not in self._by_issue:
            self._by_issue[kind, text] = self._append(kind, text, detail, screen_id, None, test)

    def _settled(self, device: Device) -> tuple[dict, bytes]:
        """The screen and its picture, once two readings in a row agree."""
        before = self._read(device)
        picture = b""
        for _ in range(SETTLE_TRIES):
            time.sleep(SETTLE_PAUSE)
            picture = (self.page.picture() if device.id == WEB_DEVICE else None) or self._maestro.screenshot(device.id)
            after = self._read(device)
            if after == before:
                break
            before = after
        return before, picture

    def _read(self, device: Device) -> dict:
        tree = self._maestro.inspect(device.id)
        return iphone.with_kinds(tree, iphone.items(device.id)) if device.platform == "ios" else tree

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


def _keyboard(device: Device, tree: dict) -> float | None:
    """Where the on-screen keyboard starts, in the screen's own units, or None if it is closed."""
    return keyboard_top(device.id) if device.platform == "android" else tree.get("keyboard_top")


def _test(flow: Flow | Exploration, device: Device, steps: list[dict], failure: str | None, seconds: int) -> dict:
    return {"name": flow.name, "file": flow.path.name, "device": f"{device.name} ({device.platform})",
            "ok": failure is None, "failure": failure, "seconds": seconds,
            "steps": steps, "steps_total": len(flow.steps), "checked_every_step": flow.is_split}


def _not_run(flow: Flow | Exploration, device: Device | None) -> dict:
    target = Device(WEB_DEVICE, "Chromium", "web") if flow.is_web or device is None else device
    return _test(flow, target, [], "Not run, because the run stopped before this test.", 0)


def _short(message: str) -> str:
    return re.sub(r"\s+", " ", message).replace("Failed to run flow: ", "").strip()[:300]

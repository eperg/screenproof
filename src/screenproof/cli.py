"""The screenproof command."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
import traceback
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__, changes, compare, explore, followup, followup_pdf, personas, report, screenmap, written
from .android import find_adb
from .channel import is_address, is_local
from .flows import FlowError, find_flows, load_flow
from .maestro import Maestro, MaestroError
from .review import ReviewError, apply_review, load_results
from .runner import Options, choose_device, run

KNOWN_ERRORS = (FlowError, MaestroError, ReviewError, OSError, compare.ValuesError, explore.ExploreError,
                personas.PersonaError)
EXIT_OK, EXIT_FAILED, EXIT_SETUP = 0, 1, 2
REPORT_NAME, WRITTEN_NAME, MAP_NAME = "report.pdf", "report.md", "map.html"
FOLLOW_UP_NAME = "follow-up.pdf"


def main(argv: list[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    try:
        return arguments.action(arguments)
    except KNOWN_ERRORS as error:
        print(f"screenproof: {error}", file=sys.stderr)
        return EXIT_SETUP
    except Exception:  # an unexpected fault must not look like a failed test
        traceback.print_exc()
        return EXIT_SETUP
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return EXIT_SETUP


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="screenproof", description="Run Maestro flows, check every screen for layout faults, and get a PDF.")
    parser.add_argument("--version", action="version", version=f"screenproof {__version__}")
    commands = parser.add_subparsers(required=True, metavar="command")

    test = commands.add_parser("test", help="run flows and write a report")
    test.add_argument("flows", nargs="+", type=Path, help="flow files or folders")
    _add_run_options(test)
    test.set_defaults(action=_test)

    robot = commands.add_parser("explore", help="open every screen of an app or website without a flow, and write a report")
    robot.add_argument("app", help="the app's id, such as com.example.shop, or the address of a website")
    robot.add_argument("--test-system", action="store_true",
                       help="confirm that the app uses a test system and made-up accounts. Needed, as real buttons are tapped")
    robot.add_argument("--start", type=Path, metavar="FLOW", help="a flow to run first, for example to sign in")
    robot.add_argument("--avoid", action="append", default=[], metavar="WORD", help="another word on buttons to leave alone")
    robot.add_argument("--test-site", metavar="HOST",
                       help="for a site that is not on this computer: its name, to confirm it is a test site")
    robot.add_argument("--look-only", action="store_true",
                       help="for a live website: open its links and check each page, but press nothing and send nothing")
    robot.add_argument("--allow-sending", action="store_true",
                       help="let a website's own scripts send data to it. Some sites show nothing without this")
    robot.add_argument("--allow-path", action="append", default=[], metavar="PATH",
                       help="an address on the website that is safe although it looks risky, such as /cancel-policy")
    robot.add_argument("--avoid-covers", action="append", default=[], metavar="CODE",
                       help="confirm that your --avoid words are enough for this language, such as ja")
    robot.add_argument("--allow", action="append", default=[], metavar="NAME",
                       help="the full name of a button that is safe to tap, such as 'My bookings'")
    robot.add_argument("--max-screens", type=_positive, default=40, help="stop after this many screens (default: 40)")
    robot.add_argument("--minutes", type=_positive, default=10, help="stop after this many minutes (default: 10)")
    _add_run_options(robot)
    robot.set_defaults(action=_explore)

    again = commands.add_parser("report", help="build the reports again, with a review if you have one")
    again.add_argument("results", type=Path, help="results folder")
    again.add_argument("--review", type=Path, help="JSON file with findings to add and dismiss")
    again.add_argument("--since", type=Path, metavar="EARLIER",
                       help="an earlier results folder. Also writes a short report of what changed since then")
    again.set_defaults(action=_report)

    people = commands.add_parser("personas", help="list the personas")
    people.add_argument("--personas-file", type=Path, metavar="FILE", help="YAML file with your own personas")
    people.set_defaults(action=_personas)

    changed = commands.add_parser("changed", help="list the screens that changed since the last reviewed run")
    changed.add_argument("results", type=Path, help="results folder")
    changed.add_argument("--since", type=Path, help="an earlier results folder with a review (default: the newest one)")
    changed.set_defaults(action=_changed)

    doctor = commands.add_parser("doctor", help="check that everything needed is installed")
    doctor.set_defaults(action=_doctor)
    return parser


def _add_run_options(test: argparse.ArgumentParser) -> None:
    test.add_argument("-e", "--env", action="append", default=[], metavar="NAME=VALUE", help="a variable for the flows")
    test.add_argument("--device", help="device id, when more than one is switched on")
    test.add_argument("--platform", choices=("android", "ios"), help="use the device of this kind")
    test.add_argument("--app-name", default="App", help="the name on the report")
    test.add_argument("--out", type=Path, help="results folder (default: screenproof-results/<date and time>)")
    test.add_argument("--persona", action="append", default=[], metavar="ID",
                      help="run the flows as this persona. Repeat for more, or use 'all'. See 'screenproof personas'")
    test.add_argument("--personas-file", type=Path, metavar="FILE", help="YAML file with your own personas")
    test.add_argument("--fail-on-faults", action="store_true", help="also exit with 1 when a high or medium fault is found")
    test.add_argument("--values", type=Path, metavar="FILE", help="YAML file of values that must agree between screens")


def _positive(text: str) -> float:
    value = float(text)
    if not 0 < value < 1000:
        raise argparse.ArgumentTypeError("must be more than 0 and less than 1000")
    return value


def _environment(pairs: list[str]) -> dict[str, str]:
    env = {}
    for pair in pairs:
        name, equals, value = pair.partition("=")
        if not equals or not name:
            raise FlowError("Variables must look like NAME=VALUE.")
        env = {**env, name: value}
    return env


def _results_folder(wanted: Path | None) -> Path:
    folder = wanted or Path("screenproof-results") / datetime.now().strftime("%Y-%m-%d-%H%M%S")
    if folder.exists() and any(folder.iterdir()):
        raise OSError(f"{folder} is not empty. Choose another folder with --out.")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _test(arguments: argparse.Namespace) -> int:
    return _run(arguments, [load_flow(p) for p in find_flows(arguments.flows)], arguments.platform)


def _explore(arguments: argparse.Namespace) -> int:
    is_web = is_address(arguments.app)
    if arguments.look_only:
        _check_look_only(arguments, is_web)
    elif not arguments.test_system:
        raise explore.ExploreError("The explorer taps real buttons. If the app uses a test system and made-up accounts, "
                                   "add --test-system. Never explore an app that uses live data.")
    if is_web:
        _check_site(arguments.app, arguments.test_site, arguments.look_only)
    elif not re.fullmatch(r"[A-Za-z][\w-]*(\.[\w-]+)+", arguments.app):
        raise explore.ExploreError(f"{arguments.app} is not an app id, such as com.example.shop, or a web address.")
    first = [load_flow(arguments.start)] if arguments.start else []
    plan = explore.Exploration(arguments.app, arguments.max_screens, arguments.minutes,
                               avoid=tuple(arguments.avoid), covers=tuple(arguments.avoid_covers),
                               allow=tuple(arguments.allow), is_web=is_web,
                               lets_send=arguments.allow_sending, safe_paths=tuple(arguments.allow_path),
                               looks_only=arguments.look_only)
    return _run(arguments, [*first, plan], arguments.platform)


def _check_look_only(arguments: argparse.Namespace, is_web: bool) -> None:
    if not is_web:
        raise explore.ExploreError("--look-only is for websites. An app cannot be explored without pressing buttons.")
    if arguments.start or arguments.allow_sending:
        raise explore.ExploreError("--look-only never signs in or sends anything, so it does not go with --start "
                                   "or --allow-sending.")


def _check_site(address: str, named: str | None, looks_only: bool) -> None:
    """Only a site on this computer, or one that was named as a test site, may be explored by pressing its buttons."""
    parts = urlsplit(address)
    if not parts.hostname or parts.username is not None or "\\" in address:
        raise explore.ExploreError("Give the address of the site, such as http://localhost:3000, with no name or password in it.")
    if not looks_only and not is_local(address) and (named or "").casefold() != parts.hostname.casefold():
        raise explore.ExploreError(f"{parts.hostname} is not on this computer. If it is a test site with made-up data, "
                                   f"add --test-site {parts.hostname}. For a live site, use --look-only, which presses nothing.")


def _run(arguments: argparse.Namespace, flows: list, platform: str | None) -> int:
    values = compare.load_values(arguments.values) if arguments.values else []
    env = _environment(arguments.env)
    people = personas.choose(arguments.persona, arguments.personas_file)
    for plan in flows:
        if isinstance(plan, explore.Exploration):
            plan.check_languages([p.language for p in people])
    out = _results_folder(arguments.out)
    signal.signal(signal.SIGTERM, _interrupt)  # so that a persona's settings are put back
    with Maestro(out / "maestro.log") as maestro:
        needs_device = any(not f.is_web for f in flows)
        device = choose_device(maestro.devices(), arguments.device, platform) if needs_device else None
        results = run(maestro, flows, device, Options(out, env, arguments.app_name, values), _say, people)
    _say(_summary(results))
    _write(out, results)
    if results["stopped"]:
        print(f"screenproof: the run stopped early. {results['stopped']}", file=sys.stderr)
        return EXIT_SETUP
    failed = any(not t["ok"] for t in results["tests"])
    faults = any(f["severity"] != "low" for f in results["findings"])
    return EXIT_FAILED if failed or (arguments.fail_on_faults and faults) else EXIT_OK


def _report(arguments: argparse.Namespace) -> int:
    results = load_results(arguments.results)
    if arguments.review:
        results = apply_review(results, arguments.review)
    # Compared first, so that a mistake in the review is found before any report is replaced.
    follow_up = followup.compare(arguments.results, results, arguments.since) if arguments.since else None
    _write(arguments.results, results)
    if follow_up:
        path = followup_pdf.build(arguments.results, results, follow_up, arguments.results / FOLLOW_UP_NAME)
        _say(f"Follow-up: {path.resolve()}\nIts rows: {(arguments.results / followup.ROWS_NAME).resolve()}")
    return EXIT_OK


def _write(folder: Path, results: dict) -> None:
    pdf = report.build(folder, results, folder / REPORT_NAME)  # first, as it draws the marked pictures
    words = written.build(folder, results, folder / WRITTEN_NAME)
    chart = screenmap.build(results, folder / MAP_NAME)
    _say(f"Report: {pdf.resolve()}\nWritten report: {words.resolve()}\nScreen map: {chart.resolve()}")


def _interrupt(*_signal) -> None:
    raise KeyboardInterrupt


def _personas(arguments: argparse.Namespace) -> int:
    for person in personas.choose(["all"], arguments.personas_file):
        _say(f"{person.id:<12}{person.settings}\n{'':<12}{person.about}")
    return EXIT_OK


def _changed(arguments: argparse.Namespace) -> int:
    plan = changes.plan(arguments.results, arguments.since)
    _say(f"Compared with {plan['since']}." if plan["since"]
         else "No earlier run with a review was found, so every screen is new.")
    _say(f"{len(plan['look_at'])} to look at, {len(plan['unchanged'])} unchanged.")
    for item in plan["look_at"]:
        _say(f"  {item['screen']}  {item.get('as', '')}  after: {item['after']}")
    _say(f"List: {(arguments.results / changes.PLAN_NAME).resolve()}")
    _warn_about_key()
    return EXIT_OK


def _warn_about_key() -> None:
    if os.environ.get("ANTHROPIC_API_KEY"):
        _say("Note: ANTHROPIC_API_KEY is set, so Claude Code may charge a review to that key and not to your Claude plan.")


def _doctor(_arguments: argparse.Namespace) -> int:
    maestro = shutil.which("maestro")
    java_ok = _runs(["java", "-version"])
    rows = [("Maestro", bool(maestro), "needed. https://docs.maestro.dev/getting-started/installing-maestro"),
            ("Java", java_ok, "needed by Maestro. Install Java 17 or later and set JAVA_HOME"),
            ("adb", bool(find_adb()), "for Android. Without it, button sizes are estimated"),
            ("Xcode tools", bool(shutil.which("xcrun")), "for iOS simulators, on a Mac only")]
    for name, ok, note in rows:
        _say(f"{'ok     ' if ok else 'missing'}  {name}{'' if ok else ': ' + note}")
    _warn_about_key()
    return EXIT_OK if maestro and java_ok else EXIT_SETUP


def _runs(command: list[str]) -> bool:
    try:
        return subprocess.run(command, capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _summary(results: dict) -> str:
    passed = sum(t["ok"] for t in results["tests"])
    counts = {level: sum(f["severity"] == level and f["kind"] != "failed-step" for f in results["findings"])
              for level in ("high", "medium", "low")}
    faults = counts["high"] + counts["medium"]
    return (f"\n{passed} of {len(results['tests'])} tests passed. {len(results['screens'])} screens checked. "
            f"Faults: {faults}. Smaller points: {counts['low']}.")


def _say(text: str) -> None:
    print(text, flush=True)

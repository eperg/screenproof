"""The screenproof command."""

from __future__ import annotations

import argparse
import shutil
import signal
import subprocess
import sys
import traceback
from datetime import datetime
from pathlib import Path

from . import __version__, personas, report, screenmap, written
from .flows import FlowError, find_flows, load_flow
from .maestro import Maestro, MaestroError
from .review import ReviewError, apply_review, load_results
from .runner import Options, choose_device, run

EXIT_OK, EXIT_FAILED, EXIT_SETUP = 0, 1, 2
REPORT_NAME, WRITTEN_NAME, MAP_NAME = "report.pdf", "report.md", "map.html"


def main(argv: list[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    try:
        return arguments.action(arguments)
    except (FlowError, MaestroError, personas.PersonaError, ReviewError, OSError) as error:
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
    test.add_argument("-e", "--env", action="append", default=[], metavar="NAME=VALUE", help="a variable for the flows")
    test.add_argument("--device", help="device id, when more than one is switched on")
    test.add_argument("--platform", choices=("android", "ios"), help="use the device of this kind")
    test.add_argument("--app-name", default="App", help="the name on the report")
    test.add_argument("--out", type=Path, help="results folder (default: screenproof-results/<date and time>)")
    test.add_argument("--persona", action="append", default=[], metavar="ID",
                      help="run the flows as this persona. Repeat for more, or use 'all'. See 'screenproof personas'")
    test.add_argument("--personas-file", type=Path, metavar="FILE", help="YAML file with your own personas")
    test.add_argument("--fail-on-faults", action="store_true", help="also exit with 1 when a high or medium fault is found")
    test.set_defaults(action=_test)

    again = commands.add_parser("report", help="build the reports again, with a review if you have one")
    again.add_argument("results", type=Path, help="results folder")
    again.add_argument("--review", type=Path, help="JSON file with findings to add and dismiss")
    again.set_defaults(action=_report)

    people = commands.add_parser("personas", help="list the personas")
    people.add_argument("--personas-file", type=Path, metavar="FILE", help="YAML file with your own personas")
    people.set_defaults(action=_personas)

    doctor = commands.add_parser("doctor", help="check that everything needed is installed")
    doctor.set_defaults(action=_doctor)
    return parser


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
    flows = [load_flow(p) for p in find_flows(arguments.flows)]
    env = _environment(arguments.env)
    people = personas.choose(arguments.persona, arguments.personas_file)
    if people and all(f.is_web for f in flows):
        raise personas.PersonaError("Personas change phone settings, so they do not work with web flows.")
    out = _results_folder(arguments.out)
    signal.signal(signal.SIGTERM, _interrupt)  # so that a persona's settings are put back
    with Maestro(out / "maestro.log") as maestro:
        needs_device = any(not f.is_web for f in flows)
        device = choose_device(maestro.devices(), arguments.device, arguments.platform) if needs_device else None
        results = run(maestro, flows, device, Options(out, env, arguments.app_name), _say, people)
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
    _write(arguments.results, results)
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


def _doctor(_arguments: argparse.Namespace) -> int:
    maestro = shutil.which("maestro")
    java_ok = _runs(["java", "-version"])
    rows = [("Maestro", bool(maestro), "needed. https://docs.maestro.dev/getting-started/installing-maestro"),
            ("Java", java_ok, "needed by Maestro. Install Java 17 or later and set JAVA_HOME"),
            ("adb", bool(personas.find_adb()), "for Android. Without it, button sizes are estimated"),
            ("Xcode tools", bool(shutil.which("xcrun")), "for iOS simulators, on a Mac only")]
    for name, ok, note in rows:
        _say(f"{'ok     ' if ok else 'missing'}  {name}{'' if ok else ': ' + note}")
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

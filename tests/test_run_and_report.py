import json

import pytest
from PIL import Image

from screenproof import annotate, cli, paper, report
from screenproof.flows import load_flow
from screenproof.maestro import Device, Maestro, MaestroError
from screenproof.review import ReviewError, apply_review, load_results
from screenproof.runner import Options, choose_device, run

from .conftest import FakeMaestro, node, tree

PHONE = Device("emulator-1", "Pixel", "android")


@pytest.fixture
def finished(tmp_path, canvas, monkeypatch):
    """A run of two tests: one passes on a screen with a fault, one fails."""
    monkeypatch.setattr("screenproof.runner.android_density", lambda _id: 2.625)
    image, write = canvas
    box = write(100, 300, "Confirm b...")
    screens = [(tree(node(box, "Confirm booking")), image), (tree(node([1, 1, 9, 9])), Image.new("RGB", (1080, 1920)))]
    good = tmp_path / "good.yaml"
    good.write_text("appId: demo\nname: Good\n---\n- launchApp\n- tapOn: Next\n")
    bad = tmp_path / "bad.yaml"
    bad.write_text("appId: demo\nname: Bad\n---\n- assertVisible: Refund\n- tapOn: Never\n")
    out = tmp_path / "out"
    out.mkdir()
    maestro = FakeMaestro(screens, fail_on="Refund")
    results = run(maestro, [load_flow(good), load_flow(bad)], PHONE, Options(out, {"PIN": "hunter22"}, "Demo"), lambda _t: None)
    return out, results


def test_results_hold_the_fault_and_the_failure(finished):
    out, results = finished
    assert [t["ok"] for t in results["tests"]] == [True, False]
    assert [f["kind"] for f in results["findings"]] == ["cut-off", "failed-step"]
    assert len(results["tests"][1]["steps"]) == 1, "stops at the failed step"
    assert load_results(out)["app"] == "Demo"


def test_variable_values_are_removed_from_results(finished):
    out, _ = finished
    assert "hunter22" not in (out / "results.json").read_text()


def test_text_typed_by_a_flow_is_removed_from_results(tmp_path, canvas):
    image, write = canvas
    box = write(100, 300, "hunter...")
    flow = tmp_path / "a.yaml"
    flow.write_text("appId: demo\n---\n- inputText: hunter2hunter2\n")
    screens = [(tree(node(box, "hunter2hunter2")), image)]
    (tmp_path / "out").mkdir()
    results = run(FakeMaestro(screens), [load_flow(flow)], Device("x", "x", "ios"), Options(tmp_path / "out", {}, "Demo"),
                  lambda _t: None)
    assert results["findings"][0]["text"] == "***"
    assert "hunter2" not in (tmp_path / "out/results.json").read_text()


def test_tests_after_an_early_stop_are_listed_as_not_run(stub_maestro, tmp_path):
    for name, target in (("1", "Crash"), ("2", "Fine")):
        (tmp_path / f"{name}.yaml").write_text(f"url: https://example.com\n---\n- tapOn: {target}\n")
    out = tmp_path / "out"
    assert cli.main(["test", str(tmp_path / "1.yaml"), str(tmp_path / "2.yaml"), "--out", str(out)]) == 2
    first, second = load_results(out)["tests"]
    assert not first["ok"] and not second["ok"] and second["failure"].startswith("Not run")


def test_an_unexpected_fault_does_not_look_like_a_failed_test(tmp_path, monkeypatch):
    monkeypatch.setattr("screenproof.cli.load_results", lambda _f: 1 / 0)
    assert cli.main(["report", str(tmp_path)]) == 2


def test_the_same_screen_is_kept_once(finished):
    _, results = finished
    assert len(results["screens"]) == 2


def test_report_is_a_pdf_and_leaves_the_originals_unmarked(finished):
    out, results = finished
    before = (out / "screens/s001.png").read_bytes()
    pdf = report.build(out, results, out / "report.pdf")
    assert pdf.read_bytes().startswith(b"%PDF")
    assert (out / "screens/s001.png").read_bytes() == before
    marked = Image.open(next((out / "marked").glob("f001-*.png")))
    assert annotate.RED in {c for _, c in marked.getcolors(1_000_000)}


def test_a_long_report_with_every_section_builds(finished, tmp_path):
    out, results = finished
    many = [{**results["findings"][0], "id": f"x{n}", "kind": "overlap", "detail": "word " * 60} for n in range(9)]
    small = [{**results["findings"][0], "id": f"y{n}", "severity": "low", "kind": "small-target"} for n in range(60)]
    full = {**results, "findings": many + small, "screens": results["screens"] * 30, "summary": "Zażółć £5 “quoted”",
            "dismissed": [{**many[0], "reason": "Floating bar"}]}
    assert report.build(out, full, tmp_path / "long.pdf").stat().st_size > 10_000


def test_review_adds_and_dismisses(finished, tmp_path):
    _, results = finished
    review = tmp_path / "review.json"
    review.write_text(json.dumps({
        "reviewer": "Claude", "summary": "Fine.", "not_tested": ["Refunds"],
        "dismiss": [{"id": "f001", "reason": "Meant to be short"}],
        "add": [{"screen": "s001", "box": [10, 10, 90, 90], "title": "Wrong date", "severity": "high"}]}))
    reviewed = apply_review(results, review)
    assert [f["title"] for f in reviewed["findings"]] == ["Test step failed", "Wrong date"]
    assert reviewed["dismissed"][0]["reason"] == "Meant to be short"
    assert len(results["findings"]) == 2, "the first results are unchanged"


@pytest.mark.parametrize("review", [
    {"dismiss": [{"id": "f999", "reason": "x"}]},
    {"dismiss": [{"id": "f001"}]},
    {"dismiss": [{"id": "f002", "reason": "hide the failure"}]},
    {"add": [{"screen": "s999", "title": "x", "severity": "low"}]},
    {"add": [{"screen": "s001", "title": "x", "severity": "huge"}]},
    {"add": [{"screen": "s001", "title": "x", "severity": "low", "box": [50, 50, 10, 10]}]},
    {"add": [{"screen": "s001", "title": "x", "severity": "low", "box": [0, 0, 5000, 10]}]},
    {"add": [{"screen": "s001", "severity": "low"}]},
    {"dismiss": ["f001"]},
    {"add": {"screen": "s001"}},
    [],
])
def test_a_wrong_review_is_refused(finished, tmp_path, review):
    path = tmp_path / "review.json"
    path.write_text(json.dumps(review))
    with pytest.raises(ReviewError):
        apply_review(finished[1], path)


@pytest.mark.parametrize("box", [[0, 0, 3, 3], [95, 95, 100, 100], [0, 0, 100, 100], [50, 50, 50, 50]])
def test_marking_works_at_the_edges(tmp_path, box):
    Image.new("RGB", (100, 100), "white").save(tmp_path / "a.png")
    assert annotate.mark(tmp_path / "a.png", [box], tmp_path / "m/a.png").exists()


@pytest.mark.parametrize("box", [[0, 0, 10, 10], [1900, 1300, 2000, 1390], [100, 600, 1900, 700], [0, 0, 2000, 1390]])
def test_wide_screens_are_shown_close_up_with_the_fault_in_view(box):
    x1, y1, x2, y2 = paper.area({"width": 2000, "height": 1390}, [box])
    assert 0 <= x1 <= box[0] and 0 <= y1 <= box[1] and box[2] <= x2 <= 2000 and box[3] <= y2 <= 1390


def test_choosing_a_device():
    ios = Device("sim-1", "iPhone", "ios")
    web = Device("chromium", "Chromium", "web")
    assert choose_device([PHONE, web], None, None) == PHONE
    assert choose_device([PHONE, ios], None, "ios") == ios
    assert choose_device([PHONE, ios], "emulator-1", None) == PHONE
    for devices in ([PHONE, ios], [web]):
        with pytest.raises(MaestroError):
            choose_device(devices, None, None)


STUB = '''#!{python}
import base64, json, sys
PNG = {png!r}
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m: continue
    name = m["params"].get("name")
    if m["method"] == "initialize": r = {{}}
    elif name == "list_devices": r = {{"content": [{{"type": "text", "text": "Viewer is at ..."}}, {{"type": "text", "text": json.dumps({{"devices": [{{"device_id": "chromium", "platform": "web", "connected": True}}]}})}}]}}
    elif name == "run" and "Broken" in m["params"]["arguments"]["yaml"]: r = {{"isError": True, "content": [{{"type": "text", "text": "Failed to run flow: no"}}]}}
    elif name == "run" and "Crash" in m["params"]["arguments"]["yaml"]: sys.exit(1)
    elif name == "run": r = {{"content": [{{"type": "text", "text": json.dumps({{"success": True}})}}]}}
    elif name == "inspect_screen": r = {{"content": [{{"type": "text", "text": json.dumps({{"ui_schema": {{"platform": "ios"}}, "elements": [{{"b": "[0,0][100,200]", "txt": "Hello"}}]}})}}]}}
    else: r = {{"content": [{{"type": "image", "data": PNG}}]}}
    print("a line of log"); print(json.dumps({{"jsonrpc": "2.0", "id": m["id"], "result": r}}), flush=True)
'''


@pytest.fixture
def stub_maestro(tmp_path, monkeypatch):
    """A small program that answers like `maestro mcp`, put first on the PATH."""
    import base64
    import os
    import sys

    from .conftest import png
    folder = tmp_path / "bin"
    folder.mkdir()
    program = folder / "maestro"
    program.write_text(STUB.format(python=sys.executable, png=base64.b64encode(png(Image.new("RGB", (100, 200)))).decode()))
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")


@pytest.mark.parametrize("target, code", [("Fine", 0), ("Broken", 1), ("Crash", 2)])
def test_the_command_from_start_to_finish(stub_maestro, tmp_path, target, code):
    flow = tmp_path / "web.yaml"
    flow.write_text(f"url: https://example.com\n---\n- launchApp\n- tapOn: {target}\n")
    out = tmp_path / "out"
    assert cli.main(["test", str(flow), "--out", str(out), "-e", "A=b"]) == code
    assert (out / "report.pdf").exists(), "a run that stops early still leaves a report"
    assert cli.main(["report", str(out)]) == 0


def test_an_existing_results_folder_is_never_overwritten(tmp_path):
    flow = tmp_path / "web.yaml"
    flow.write_text("url: https://example.com\n---\n- launchApp\n")
    assert cli.main(["test", str(flow), "--out", str(tmp_path)]) == 2


def test_missing_maestro_gives_a_clear_error(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(MaestroError, match="not installed"):
        Maestro(tmp_path / "log")

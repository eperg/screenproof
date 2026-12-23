import pytest
import yaml

from screenproof.flows import FlowError, describe, find_flows, load_flow


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_each_command_becomes_a_step_with_the_header(tmp_path):
    flow = load_flow(write(tmp_path / "a.yaml", "appId: demo\nname: Buy\n---\n- launchApp\n- tapOn: Pay\n- takeScreenshot: end\n"))
    assert flow.name == "Buy" and flow.is_split and not flow.is_web
    assert [s.label for s in flow.steps] == ["launchApp", "tapOn: Pay", "Screenshot: end"]
    assert list(yaml.safe_load_all(flow.steps[1].yaml_text)) == [{"appId": "demo", "name": "Buy"}, [{"tapOn": "Pay"}]]
    assert flow.steps[2].yaml_text is None


def test_a_url_header_means_web(tmp_path):
    assert load_flow(write(tmp_path / "a.yaml", "url: https://example.com\n---\n- launchApp\n")).is_web


def test_sub_flow_paths_become_absolute_even_when_nested(tmp_path):
    write(tmp_path / "sub/_in.yaml", "appId: demo\n---\n- tapOn: Go\n")
    text = "appId: demo\n---\n- retry:\n    commands:\n      - runFlow:\n          file: sub/_in.yaml\n- runFlow: sub/_in.yaml\n"
    steps = load_flow(write(tmp_path / "a.yaml", text)).steps
    wanted = str((tmp_path / "sub/_in.yaml").resolve())
    assert wanted in steps[0].yaml_text and wanted in steps[1].yaml_text


@pytest.mark.parametrize("commands", [
    "- evalScript: ${output.a = 1}\n- inputText: ${output.a}",
    "- copyTextFrom: Code\n- pasteText",
    "- copyTextFrom: Code\n- inputText: ${maestro.copiedText}",
    "- runFlow: _set.yaml\n- inputText: ${output.a}",
    "- runScript: set.js\n- inputText: ${output.a}",
    "- evalScript: ${x = 1}\n- inputText: ${x}",
    "- runScript: missing.js\n- back",
    "- tapOn: ${output['a']}\n- back",
])
def test_flows_that_pass_values_between_steps_are_kept_whole(tmp_path, commands):
    write(tmp_path / "_set.yaml", "appId: demo\n---\n- evalScript: ${output.a = 1}\n")
    write(tmp_path / "set.js", "output.a = 1")
    flow = load_flow(write(tmp_path / "a.yaml", f"appId: demo\n---\n- launchApp\n{commands}\n"))
    assert not flow.is_split and len(flow.steps) == 1


def test_a_value_used_inside_one_step_does_not_stop_splitting(tmp_path):
    write(tmp_path / "_in.yaml", "appId: demo\n---\n- evalScript: ${output.mail = URL}\n- inputText: ${output.mail}\n")
    flow = load_flow(write(tmp_path / "a.yaml", "appId: demo\n---\n- runFlow: _in.yaml\n- tapOn: Pay\n- back\n"))
    assert flow.is_split and len(flow.steps) == 3


def test_hooks_keep_a_flow_whole(tmp_path):
    text = "appId: demo\nonFlowStart:\n  - clearState\n---\n- launchApp\n- back\n"
    assert not load_flow(write(tmp_path / "a.yaml", text)).is_split


def test_typed_text_never_appears_in_a_label():
    assert "hunter2" not in describe({"inputText": "hunter2"}) + describe({"inputText": {"text": "hunter2", "label": "hunter2"}})


def test_folder_follows_config_order_and_skips_sub_flows(tmp_path):
    write(tmp_path / "config.yaml", "flows: ['[0-9]*.yaml']\nexecutionOrder:\n  flowsOrder: [02-b, 01-a]\n")
    for name in ("01-a", "02-b", "03-c", "other", "_sub"):
        write(tmp_path / f"{name}.yaml", "appId: demo\n---\n- back\n")
    assert [p.stem for p in find_flows([tmp_path])] == ["02-b", "01-a", "03-c"]


@pytest.mark.parametrize("text", ["just words", "appId: demo\n---\nname: no list\n", "a: [\n"])
def test_bad_files_give_a_clear_error(tmp_path, text):
    with pytest.raises(FlowError):
        load_flow(write(tmp_path / "a.yaml", text))


def test_missing_or_empty_folders_give_a_clear_error(tmp_path):
    with pytest.raises(FlowError):
        find_flows([tmp_path / "nowhere"])
    with pytest.raises(FlowError):
        find_flows([tmp_path])


@pytest.mark.parametrize("value", ["Yes", "Off", "007123", "+447700900123", "1:30", "1.50", "2026-12-23", "~", '"Off"', "'1'"])
def test_values_reach_maestro_exactly_as_written(tmp_path, value):
    flow = load_flow(write(tmp_path / "a.yaml", f"appId: demo\n---\n- tapOn: {value}\n"))
    assert flow.steps[0].yaml_text.endswith(f"- tapOn: {value}\n")


def test_folder_honours_tags(tmp_path):
    write(tmp_path / "config.yaml", "excludeTags: [wip]\nincludeTags: [smoke]\n")
    for name, tags in (("a", "[smoke]"), ("b", "[smoke, wip]"), ("c", "[other]")):
        write(tmp_path / f"{name}.yaml", f"appId: demo\ntags: {tags}\n---\n- back\n")
    assert [p.stem for p in find_flows([tmp_path])] == ["a"]


def test_a_double_star_finds_flows_in_folders(tmp_path):
    write(tmp_path / "config.yaml", "flows: ['**']\n")
    write(tmp_path / "deep/er/a.yaml", "appId: demo\n---\n- back\n")
    assert [p.stem for p in find_flows([tmp_path])] == ["a"]


def test_file_names_with_variables_and_pictures_get_the_flow_folder(tmp_path):
    text = "appId: demo\n---\n- runFlow: login-${WHO}.yaml\n- assertScreenshot: base/home.png\n- addMedia:\n    - a.png\n"
    flow = load_flow(write(tmp_path / "a.yaml", text))
    sent = "".join(s.yaml_text for s in flow.steps)
    folder = str(tmp_path.resolve())
    assert not flow.is_split, "the sub-flow cannot be read before the run, so it may share values"
    assert all(f"{folder}/{name}" in sent for name in ("login-${WHO}.yaml", "base/home.png", "a.png"))


@pytest.mark.parametrize("text", [
    "- extractTextWithAI: the code\n- inputText: ${aiOutput}\n",
    "- copyTextFrom: Code\n- runFlow:\n    when:\n      visible: A\n    commands:\n      - pasteText\n",
])
def test_more_ways_of_passing_values_on(tmp_path, text):
    assert not load_flow(write(tmp_path / "a.yaml", f"appId: demo\n---\n{text}")).is_split


def test_sub_flows_in_folders_with_spaces_are_followed(tmp_path):
    write(tmp_path / "my flows/_s.yaml", "appId: demo\n---\n- evalScript: ${output.a = 1}\n- inputText: secret words\n")
    flow = load_flow(write(tmp_path / "a.yaml", "appId: demo\n---\n- runFlow: my flows/_s.yaml\n- tapOn: ${output.a}\n"))
    assert not flow.is_split and flow.typed == ("secret words",)


def test_a_flow_that_runs_itself_does_not_loop(tmp_path):
    assert load_flow(write(tmp_path / "a.yaml", "appId: demo\n---\n- runFlow: a.yaml\n")).is_split


@pytest.mark.parametrize("config", ["flows: all", "executionOrder: [a]", "excludeTags: wip"])
def test_a_bad_config_gives_a_clear_error(tmp_path, config):
    write(tmp_path / "config.yaml", config)
    write(tmp_path / "a.yaml", "appId: demo\n---\n- back\n")
    with pytest.raises(FlowError):
        find_flows([tmp_path])

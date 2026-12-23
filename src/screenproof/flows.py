"""Finds Maestro flows and splits each one into steps that can be checked one at a time.

Flows are handled as YAML nodes, not as Python values. Python would turn `007123` into a number and
`Yes` into `true`, and Maestro would then type or look for the wrong thing.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import yaml
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

# Commands whose value is a file, or that hold one under "file" or "path".
FILE_COMMANDS = {"runFlow", "runScript", "assertScreenshot", "addMedia", "retry"}
SUB_FLOW_COMMANDS = {"runFlow", "retry"}
FILE_KEYS = {"file", "path"}
PRIVATE_COMMANDS = {"inputText", "setClipboard"}
# Values made during a flow live only inside one Maestro run. A flow can be split only if no two steps use the same one.
CLIPBOARD_COMMANDS = {"copyTextFrom", "pasteText", "setClipboard"}
APP_ID = re.compile(r"[A-Za-z][\w-]*(\.[\w-]+)+")
OUTPUT_NAME = re.compile(r"\boutput\s*\.\s*(\w+)")
ANY_OUTPUT = re.compile(r"\boutput\b(?!\s*\.\s*\w)")
UNKNOWN = "?"
HOOKS = ("onFlowStart", "onFlowComplete")
LABEL_LENGTH = 90
WIDE = 1_000_000  # stops long text being folded over several lines


class FlowError(ValueError):
    """A flow file that cannot be read."""


@dataclass(frozen=True)
class Step:
    label: str
    yaml_text: str | None  # None: nothing to run, only a screen to keep


@dataclass(frozen=True)
class Flow:
    path: Path
    name: str
    is_web: bool
    steps: tuple[Step, ...]
    is_split: bool
    typed: tuple[str, ...]  # text the flow types, kept out of results
    app_id: str | None = None  # None for web flows, and when it is a variable or not an id


def find_flows(paths: list[Path]) -> list[Path]:
    found: list[Path] = []
    for path in paths:
        if path.is_dir():
            found.extend(_flows_in(path))
        elif path.is_file():
            found.append(path)
        else:
            raise FlowError(f"No such flow or folder: {path}")
    unique = list(dict.fromkeys(p.resolve() for p in found))
    if not unique:
        raise FlowError("No flows found. Flows are .yaml files; names starting with _ are treated as sub-flows.")
    return unique


def _flows_in(folder: Path) -> list[Path]:
    config = _config(folder)
    # A bare ** matches only folders on older versions of Python.
    patterns = [re.sub(r"(^|/)\*\*$", r"\1**/*", p) for p in _texts(config, "flows", folder)] or ["*"]
    matches = {
        p for pattern in patterns for p in folder.glob(pattern)
        if p.is_file() and p.suffix in (".yaml", ".yml") and p.stem != "config" and not p.name.startswith("_")
    }
    include, exclude = set(_texts(config, "includeTags", folder)), set(_texts(config, "excludeTags", folder))
    if include or exclude:
        tags = {p: _tags(p) for p in matches}
        matches = {p for p in matches if (not include or tags[p] & include) and not tags[p] & exclude}
    order = config.get("executionOrder") or {}
    if not isinstance(order, dict):
        raise FlowError(f"{folder}/config.yaml: 'executionOrder' must have 'flowsOrder' under it.")
    rank = {name: i for i, name in enumerate(_texts(order, "flowsOrder", folder))}
    return sorted(matches, key=lambda p: (rank.get(p.stem, len(rank)), str(p)))


def _texts(config: dict, key: str, folder: Path) -> list[str]:
    value = config.get(key) or []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise FlowError(f"{folder}/config.yaml: '{key}' must be a list.")
    return value


def _tags(path: Path) -> set[str]:
    header = _value(_read(path)[0])
    tags = header.get("tags") or [] if isinstance(header, dict) else []
    return set(tags) if isinstance(tags, list) else {tags}


def _config(folder: Path) -> dict:
    for name in ("config.yaml", "config.yml"):
        if (folder / name).is_file():
            nodes = _compose(folder / name)
            config = _value(nodes[0]) if nodes else {}
            return config if isinstance(config, dict) else {}
    return {}


def _compose(path: Path) -> list[Node]:
    try:
        return list(yaml.compose_all(path.read_text(encoding="utf-8"), Loader=yaml.SafeLoader))
    except (yaml.YAMLError, UnicodeDecodeError, OSError) as error:
        raise FlowError(f"{path}: {error}") from error


def _read(path: Path) -> tuple[MappingNode, SequenceNode]:
    nodes = _compose(path)
    if len(nodes) != 2 or not isinstance(nodes[0], MappingNode) or not isinstance(nodes[1], SequenceNode):
        raise FlowError(f"{path}: expected a header (appId or url), a line with ---, then a list of commands.")
    return nodes[0], nodes[1]


def _value(node: Node):
    """The node as plain Python, with every single value kept as the text in the file."""
    if isinstance(node, MappingNode):
        return {_value(k) if isinstance(k, ScalarNode) else "": _value(v) for k, v in node.value}
    if isinstance(node, SequenceNode):
        return [_value(v) for v in node.value]
    return node.value


def load_flow(path: Path) -> Flow:
    header, commands = _read(path)
    settings = _value(header)
    plain = _value(commands)
    can_split = not any(h in settings for h in HOOKS) and not _steps_share_values(plain, path.parent)
    typed = tuple(dict.fromkeys(_typed(_with_sub_flows(plain, path.parent, {path.resolve()}))))
    for node in (header, commands):
        _make_absolute(node, path.parent.resolve())
    if can_split:
        steps = tuple(_step(header, c) for c in commands.value)
    else:
        steps = (Step("Whole flow (it passes values between steps)", _dump(header, commands.value)),)
    return Flow(path, settings.get("name") or path.stem, "url" in settings, steps, can_split, typed, _app_id(settings))


def _app_id(settings: dict) -> str | None:
    app = settings.get("appId")
    return app if isinstance(app, str) and APP_ID.fullmatch(app) else None


def _with_sub_flows(commands: list, base: Path, seen: set[Path]) -> list:
    """The commands, followed by those of every sub-flow that can be read before the run."""
    found = list(commands)
    for name in _sub_flows(commands):
        path = (base / name).resolve()
        if path.is_file() and path not in seen:
            seen.add(path)
            found += _with_sub_flows(_value(_read(path)[1]), path.parent, seen)
    return found


def _sub_flows(value) -> Iterator[str]:
    for key, inner in _pairs(value):
        if key in SUB_FLOW_COMMANDS:
            name = inner.get("file") if isinstance(inner, dict) else inner
            if isinstance(name, str):
                yield name


def _pairs(value) -> Iterator[tuple[str, object]]:
    """Every key and value, at any depth."""
    if isinstance(value, dict):
        for key, inner in value.items():
            yield key, inner
            yield from _pairs(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _pairs(inner)


def _steps_share_values(commands: list, base: Path) -> bool:
    seen: set[str] = set()
    for command in commands:
        used = _values_used([command], base, set())
        if UNKNOWN in used or used & seen:
            return True
        seen |= used
    return False


def _values_used(commands: list, base: Path, seen: set[Path]) -> set[str]:
    """Names of the values these commands make or read. UNKNOWN if that cannot be told before the run."""
    text = str(commands)
    used = _outputs_in(text)
    if "aiOutput" in text or "extractTextWithAI" in text:
        used.add("AI answer")
    if "maestro.copiedText" in text or _command_names(commands) & CLIPBOARD_COMMANDS:
        used.add("clipboard")
    for key, inner in _pairs(commands):
        if key == "evalScript" and not OUTPUT_NAME.search(str(inner)):
            used.add(UNKNOWN)
        if key == "runScript":
            used |= _script_values(inner.get("file") if isinstance(inner, dict) else inner, base)
    for name in _sub_flows(commands):
        path = (base / name).resolve()
        if "${" in name or not path.is_file():
            used.add(UNKNOWN)
        elif path not in seen:
            seen.add(path)
            used |= _values_used(_value(_read(path)[1]), path.parent, seen)
    return used


def _outputs_in(text: str) -> set[str]:
    names = {f"output.{name}" for name in OUTPUT_NAME.findall(text)}
    return names | {UNKNOWN} if re.search(r"\$\{[^}]*\boutput\b(?!\s*\.\s*\w)", text) else names


def _script_values(name: object, base: Path) -> set[str]:
    path = base / str(name)
    if not path.is_file():
        return {UNKNOWN}
    text = path.read_text(encoding="utf-8", errors="replace")
    return {UNKNOWN} if ANY_OUTPUT.search(text) else _outputs_in(text)


def _command_names(commands: list) -> set[str]:
    """Commands at any depth, whether written as `name: value` or as a bare name."""
    lists = [commands, *(inner for _, inner in _pairs(commands) if isinstance(inner, list))]
    return {k for k, _ in _pairs(commands)} | {c for items in lists for c in items if isinstance(c, str)}


def _typed(commands: list) -> Iterator[str]:
    for key, inner in _pairs(commands):
        if key in PRIVATE_COMMANDS:
            text = inner.get("text") if isinstance(inner, dict) else inner
            if isinstance(text, str) and "${" not in text:
                yield text


def _make_absolute(node: Node, base: Path) -> None:
    """Points file names at the flow's own folder, as Maestro is given each step without a file."""
    if isinstance(node, SequenceNode):
        for inner in node.value:
            _make_absolute(inner, base)
    if not isinstance(node, MappingNode):
        return
    for key, value in node.value:
        if key.value in FILE_COMMANDS:
            _fix_file(value, base)
        _make_absolute(value, base)


def _fix_file(value: Node, base: Path) -> None:
    if isinstance(value, ScalarNode):
        value.value = str(base / value.value)
    elif isinstance(value, SequenceNode):
        for inner in value.value:
            _fix_file(inner, base)
    elif isinstance(value, MappingNode):
        for key, inner in value.value:
            if key.value in FILE_KEYS and isinstance(inner, ScalarNode):
                inner.value = str(base / inner.value)
            elif key.value == "files":
                _fix_file(inner, base)


def _step(header: MappingNode, node: Node) -> Step:
    command = _value(node)
    if isinstance(command, dict) and "takeScreenshot" in command:
        value = command["takeScreenshot"]
        return Step(f"Screenshot: {value.get('path') if isinstance(value, dict) else value}", None)
    return Step(describe(command), _dump(header, [node]))


def _dump(header: MappingNode, commands: list[Node]) -> str:
    listing = SequenceNode("tag:yaml.org,2002:seq", list(commands), flow_style=False)
    return yaml.serialize_all([header, listing], Dumper=yaml.SafeDumper, allow_unicode=True, width=WIDE,
                              explicit_start=True)


def describe(command) -> str:
    """A short name for a command. Typed text is never shown, as it may be a password."""
    if not isinstance(command, dict) or not command:
        return str(command)
    name, value = next(iter(command.items()))
    if name in PRIVATE_COMMANDS:
        return f"{name} (text hidden)"
    if isinstance(value, dict):
        if value.get("label"):
            return str(value["label"])[:LABEL_LENGTH]
        target = next((value[k] for k in ("text", "visible", "id", "file", "element", "link", "appId") if k in value), "")
        value = target.get("text") or target.get("id") or "" if isinstance(target, dict) else target
    elif isinstance(value, list):
        value = f"{len(value)} items"
    if name in FILE_COMMANDS and value:
        value = Path(str(value)).name
    return (f"{name}: {value}" if value not in ("", None) else name)[:LABEL_LENGTH]

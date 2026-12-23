import io
import json

import pytest
from PIL import Image, ImageDraw, ImageFont

from screenproof.maestro import StepOutcome
from screenproof.report import FONTS


@pytest.fixture
def font():
    return ImageFont.truetype(str(FONTS / "DejaVuSans.ttf"), 30)


@pytest.fixture
def canvas(font):
    """A blank phone screen, 1080 x 1920, and a helper that writes on it."""
    image = Image.new("RGB", (1080, 1920), "white")
    draw = ImageDraw.Draw(image)

    def write(x, y, text, fill="black"):
        draw.text((x, y), text, font=font, fill=fill)
        return [x, y, x + round(draw.textlength(text, font=font)), y + 40]

    return image, write


def node(box, text="", **extra):
    return {"b": "[{},{}][{},{}]".format(*(round(v) for v in box)), "txt": text, **extra}


def tree(*children, platform="android", root=(0, 0, 1080, 1920)):
    return {"ui_schema": {"platform": platform}, "elements": [node(root, c=list(children))]}


def png(image):
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


class FakeMaestro:
    """Stands in for Maestro: each command that runs moves on to the next prepared screen."""

    pid = 0

    def __init__(self, screens, fail_on=None):
        self.screens, self.fail_on, self.at, self.ran = screens, fail_on, 0, []

    def run(self, _device, yaml_text, env):
        self.ran.append((yaml_text, env))
        if self.fail_on and self.fail_on in yaml_text:
            return StepOutcome(False, "Failed to run flow: Assertion is false: hunter22 is visible")
        self.at = min(len(self.ran), len(self.screens)) - 1
        return StepOutcome(True, json.dumps({"success": True}))

    def inspect(self, _device):
        return self.screens[self.at][0]

    def screenshot(self, _device):
        return png(self.screens[self.at][1])


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr("screenproof.runner.SETTLE_PAUSE", 0)
    monkeypatch.setattr("screenproof.explore.PAUSE", 0)
    monkeypatch.setattr("screenproof.runner.keyboard_top", lambda _id: None)
    monkeypatch.setattr("screenproof.iphone._out", lambda _command: None)  # tests never ask a real simulator
    monkeypatch.setattr("screenproof.runner.android_language", lambda _id, _app: "en-GB")

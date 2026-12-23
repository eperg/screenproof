import os

import pytest

from screenproof import browser
from screenproof.browser import Browser, Process, StrayPage


def page(name, opener=None):
    return {"targetId": name, "type": "page", **({"openerId": opener} if opener else {})}


@pytest.fixture
def running(tmp_path, monkeypatch):
    """A browser whose pages the test can change."""
    (tmp_path / "DevToolsActivePort").write_text("1234\n/devtools/browser/x")
    monkeypatch.setattr(browser, "descendants", lambda _pid: [Process(2, 1, f"chrome --user-data-dir={tmp_path} --x")])
    pages, asked = [page("a")], []

    def ask(url, method, _params):
        asked.append(url)
        return {"targetInfos": [*pages, {"targetId": "w", "type": "worker"}]} if method == "Target.getTargets" \
            else {"result": {"value": 1200}}
    monkeypatch.setattr(browser, "_ask", ask)
    return Browser(1), pages, asked


def test_gives_the_window_width(running):
    assert running[0].window_width() == 1200


def test_follows_a_page_the_site_opened(running):
    subject, pages, asked = running
    subject.window_width()
    pages.append(page("b", opener="a"))
    assert subject.window_width() == 1200
    assert asked[-1].endswith("/b")


def test_stops_when_something_else_opens_a_page(running):
    subject, pages, _ = running
    subject.window_width()
    pages.append(page("game"))
    with pytest.raises(StrayPage):
        subject.window_width()


def test_no_browser_means_no_width(monkeypatch):
    monkeypatch.setattr(browser, "descendants", lambda _pid: [])
    assert Browser(1).window_width() is None


def test_a_browser_that_does_not_answer_means_no_width(running, monkeypatch):
    def refuse(*_args):
        raise ConnectionRefusedError
    monkeypatch.setattr(browser, "_ask", refuse)
    assert running[0].window_width() is None


def test_finds_child_processes():
    assert any(p.pid == os.getpid() for p in browser.descendants(os.getppid()))

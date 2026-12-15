"""The axe settle seam: axe audits settled paint, not mid-transition paint.

A stub page records call order and returns configurable settle and axe verdicts,
pinning each failure face without a browser, a database or the stack.
"""

from typing import TYPE_CHECKING, Any, cast

import pytest

from app.kernel.testing import a11y

if TYPE_CHECKING:
    from pathlib import Path

    from playwright.sync_api import Page

_CLEAN_SETTLE: dict[str, Any] = {"settled": True, "running": 0}
_CLEAN_AXE: dict[str, Any] = {"verdict": "", "exemptFlagged": 0}


class _Page:
    def __init__(
        self,
        settle: object = _CLEAN_SETTLE,
        report: object = _CLEAN_AXE,
    ) -> None:
        self._settle = settle
        self._report = report
        self.calls: list[str] = []
        self.url = "http://127.0.0.1:3100/test"

    def add_script_tag(self, path: str) -> None:
        self.calls.append(f"add_script_tag:{path}")

    def evaluate(self, script: str, *args: object) -> object:
        if "getAnimations" in script:
            self.calls.append("settle")
            return self._settle
        self.calls.append("axe")
        return self._report


def _page(settle: object = _CLEAN_SETTLE, report: object = _CLEAN_AXE) -> _Page:
    return _Page(settle, report)


@pytest.fixture
def axe_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "axe.min.js"
    path.write_text("")
    monkeypatch.setattr(a11y, "AXE_PATH", path)
    return path


def test_settle_runs_before_axe_injection_and_evaluation(axe_path: Path) -> None:
    page = _page()
    a11y.assert_accessible(cast("Page", page))
    assert page.calls == ["settle", f"add_script_tag:{axe_path}", "axe"]


def test_unsettled_animations_fail_without_running_axe(axe_path: Path) -> None:
    page = _page(settle={"settled": False, "running": 2})
    with pytest.raises(pytest.fail.Exception, match=r"animations never settled.*2 still running"):
        a11y.assert_accessible(cast("Page", page))
    assert page.calls == ["settle"]


def test_axe_violations_still_fail_after_a_settled_page(axe_path: Path) -> None:
    page = _page(report={"verdict": "[serious] color-contrast: low contrast", "exemptFlagged": 0})
    with pytest.raises(pytest.fail.Exception, match=r"color-contrast: low contrast"):
        a11y.assert_accessible(cast("Page", page))
    assert page.calls == ["settle", f"add_script_tag:{axe_path}", "axe"]


def test_missing_axe_file_fails_before_any_evaluation(
    axe_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(a11y, "AXE_PATH", axe_path.with_name("missing-axe.min.js"))
    page = _page()
    with pytest.raises(pytest.fail.Exception, match=r"axe-core is missing"):
        a11y.assert_accessible(cast("Page", page))
    assert page.calls == []

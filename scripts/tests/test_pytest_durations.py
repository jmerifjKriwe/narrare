from __future__ import annotations

import json

import pytest

from scripts import pytest_durations


def test_parse_durations_sums_phases_per_file_and_keeps_files_separate() -> None:
    log = "\n".join(
        [
            "=========================== slowest 10 durations ===========================",
            "0.06s call     app/capabilities/writing/e2e/test_editor_e2e.py::test_edit",
            "1.50s setup    app/capabilities/writing/e2e/test_editor_e2e.py::test_edit",
            "0.10s teardown app/capabilities/writing/e2e/test_editor_e2e.py::test_edit",
            "2.00s call     app/capabilities/knowledge/e2e/test_sources_e2e.py::test_sources",
            "0.25s call     app/capabilities/writing/e2e/test_editor_e2e.py::test_other[x y]",
            "========== 4 passed in 5.00s ==========",
        ]
    )

    parsed = pytest_durations.parse_durations(log)

    assert list(parsed) == [
        "app/capabilities/knowledge/e2e/test_sources_e2e.py",
        "app/capabilities/writing/e2e/test_editor_e2e.py",
    ]
    assert parsed == pytest.approx(
        {
            "app/capabilities/knowledge/e2e/test_sources_e2e.py": 2.0,
            "app/capabilities/writing/e2e/test_editor_e2e.py": 1.91,
        }
    )


def test_parse_durations_strips_ansi_escape_codes() -> None:
    log = "\x1b[32m0.50s call     app/x/e2e/test_a_e2e.py::test_a\x1b[0m\r\n"

    assert pytest_durations.parse_durations(log) == {"app/x/e2e/test_a_e2e.py": 0.5}


def test_parse_durations_handles_github_timestamped_ansi_and_bom_lines() -> None:
    log = (
        "\ufeff\x1b[0m2026-12-29T03:40:12.3456789Z "
        "\x1b[32m0.50s call     app/x/e2e/test_a_e2e.py::test_a\x1b[0m\r\n"
        "2026-12-29T03:40:13.0000000Z 0.25s setup    app/x/e2e/test_a_e2e.py::test_a\n"
        "2026-12-29T03:40:14Z 1.25s call     app/x/e2e/test_b_e2e.py::test_b\n"
        "2026-12-29T03:40:15.1234567Z ========== 2 passed in 2.00s ==========\n"
    )

    assert pytest_durations.parse_durations(log) == {
        "app/x/e2e/test_a_e2e.py": 0.75,
        "app/x/e2e/test_b_e2e.py": 1.25,
    }


def test_parse_durations_strips_a_bom_from_plain_pytest_output() -> None:
    log = "\ufeff0.50s call     app/x/e2e/test_a_e2e.py::test_a\n"

    assert pytest_durations.parse_durations(log) == {"app/x/e2e/test_a_e2e.py": 0.5}


def test_parse_durations_keeps_the_spec_file_for_class_nodes_and_trailing_space() -> None:
    # Class-based node ids carry a second "::"; trailing spaces must not change
    # the spec file the duration is summed under.
    log = "0.42s call     app/x/test_spec.py::TestClass::test_method[z]   \n"

    assert pytest_durations.parse_durations(log) == {"app/x/test_spec.py": 0.42}


def test_parse_durations_ignores_unrelated_lines() -> None:
    log = "\n".join(
        [
            "0.06s call     app/x/e2e/test_a_e2e.py",
            "0.06s collect  app/x/e2e/test_a_e2e.py::test_a",
            "note: 0.5s call is not a duration line",
            "1 passed in 2.00s",
            "",
        ]
    )

    assert pytest_durations.parse_durations(log) == {}


def test_parse_durations_returns_empty_mapping_for_no_matches() -> None:
    assert pytest_durations.parse_durations("nothing to measure") == {}


def test_summarize_is_deterministic_source_first_sorted_files_and_trailing_newline() -> None:
    text = pytest_durations.summarize("measured from ci", {"b.py": 12, "a.py": 3})

    assert text == (
        '{\n  "source": "measured from ci",\n  "files": {\n    "a.py": 3,\n    "b.py": 12\n  }\n}\n'
    )
    payload = json.loads(text)
    assert list(payload) == ["source", "files"]
    assert list(payload["files"]) == ["a.py", "b.py"]
    assert text.endswith("\n")

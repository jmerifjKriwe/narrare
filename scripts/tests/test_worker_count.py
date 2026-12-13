"""Portable worker sizing: the thresholds the shell used, minus its aborts.

The xdist sizing that lived in the ``test`` and ``test-e2e`` recipes moves to
``scripts.worker_count`` unchanged where it was defined: ``test`` sizes at
4000 MB and 2000 MB available (4 and 2 workers), ``test-e2e`` at 6000 MB (2),
an attached run (``NARRE_E2E_ATTACH`` non-empty) is always serial, and an
explicit worker count wins over sizing. What changes is only the missing-data
paths: a host whose memory probe finds nothing sizes conservatively at 1
instead of aborting (``test-e2e`` under ``set -euo pipefail``) or degrading
silently, and a ``cpu_count()`` of ``None`` caps nothing instead of falling
back to a guessed core count.
"""

from __future__ import annotations

import os
import sys
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path

from scripts import worker_count

MB = 1024 * 1024


def _stub_probes(
    monkeypatch: pytest.MonkeyPatch, available_bytes: int | None, cpus: int | None
) -> None:
    monkeypatch.setattr(worker_count, "available_memory_bytes", lambda: available_bytes)
    monkeypatch.setattr(os, "cpu_count", lambda: cpus)
    monkeypatch.delenv("NARRE_E2E_ATTACH", raising=False)


@pytest.mark.parametrize(
    ("available_mb", "expected"),
    [(0, 1), (1999, 1), (2000, 2), (3999, 2), (4000, 4), (8000, 4)],
)
def test_mode_thresholds_match_the_old_test_recipe(available_mb: int, expected: int) -> None:
    assert (
        worker_count.decide_workers("test", "", available_bytes=available_mb * MB, cpu_count=16)
        == expected
    )


@pytest.mark.parametrize(
    ("available_mb", "expected"),
    [(0, 1), (5999, 1), (6000, 2), (12000, 2)],
)
def test_e2e_mode_thresholds_match_the_old_test_e2e_recipe(
    available_mb: int, expected: int
) -> None:
    assert (
        worker_count.decide_workers("e2e", "", available_bytes=available_mb * MB, cpu_count=16)
        == expected
    )


@pytest.mark.parametrize("mode", ["test", "e2e"])
def test_missing_memory_sizes_at_one_worker_in_both_modes(mode: worker_count.Mode) -> None:
    assert worker_count.decide_workers(mode, "", available_bytes=None, cpu_count=16) == 1


@pytest.mark.parametrize("mode", ["test", "e2e"])
def test_missing_memory_through_the_probing_wrapper_never_aborts(
    mode: worker_count.Mode, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stub_probes(monkeypatch, None, 16)
    assert worker_count.worker_count(mode, "") == 1


def test_explicit_workers_win_over_sizing_and_the_cpu_cap() -> None:
    assert worker_count.decide_workers("test", "2", available_bytes=8000 * MB, cpu_count=1) == 2
    assert worker_count.decide_workers("e2e", "8", available_bytes=0, cpu_count=1) == 8


def test_explicit_zero_is_serial_not_auto_sized() -> None:
    assert worker_count.decide_workers("test", "0", available_bytes=8000 * MB, cpu_count=16) == 0


@pytest.mark.parametrize("mode", ["test", "e2e"])
def test_attached_run_is_serial_in_both_modes(mode: worker_count.Mode) -> None:
    assert worker_count.decide_workers(mode, "", attached=True, available_bytes=8000 * MB) == 0


def test_attach_beats_an_explicit_count_as_it_did_in_the_recipes() -> None:
    """The recipes tested ``NARRE_E2E_ATTACH`` before the explicit argument,
    so an attached run stayed serial even when a count was passed."""
    assert worker_count.decide_workers("test", "2", attached=True, available_bytes=8000 * MB) == 0
    assert worker_count.decide_workers("e2e", "2", attached=True, available_bytes=8000 * MB) == 0


def test_an_empty_attach_value_does_not_force_serial(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``[ -n "${NARRE_E2E_ATTACH:-}" ]`` in the recipes: set-but-empty is not attached."""
    _stub_probes(monkeypatch, 4000 * MB, 16)
    monkeypatch.setenv("NARRE_E2E_ATTACH", "")
    assert worker_count.worker_count("test", "") == 4


def test_attached_wrapper_needs_no_memory_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    def explode() -> int:
        raise AssertionError("attached sizing must not probe memory")

    monkeypatch.setattr(worker_count, "available_memory_bytes", explode)
    monkeypatch.setenv("NARRE_E2E_ATTACH", "http://127.0.0.1:8000")
    assert worker_count.worker_count("test", "2") == 0
    assert worker_count.worker_count("e2e", "2") == 0


def test_test_mode_caps_at_the_cpu_count() -> None:
    assert worker_count.decide_workers("test", "", available_bytes=8000 * MB, cpu_count=2) == 2
    assert worker_count.decide_workers("test", "", available_bytes=8000 * MB, cpu_count=1) == 1


def test_cpu_count_of_none_means_no_cap() -> None:
    assert worker_count.decide_workers("test", "", available_bytes=8000 * MB, cpu_count=None) == 4


def test_cpu_count_of_none_through_the_wrapper_means_no_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_probes(monkeypatch, 8000 * MB, None)
    assert worker_count.worker_count("test", "") == 4
    assert worker_count.worker_count("e2e", "") == 2


def test_e2e_mode_is_not_cpu_capped_as_it_never_was() -> None:
    assert worker_count.decide_workers("e2e", "", available_bytes=8000 * MB, cpu_count=1) == 2


def test_probing_wrapper_sizes_from_memory_and_cpus(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_probes(monkeypatch, 6000 * MB, 16)
    assert worker_count.worker_count("test", "") == 4
    assert worker_count.worker_count("e2e", "") == 2


def test_an_unparseable_explicit_count_fails_loudly() -> None:
    with pytest.raises(ValueError, match="banana"):
        worker_count.decide_workers("test", "banana", available_bytes=8000 * MB)


def _write_meminfo(path: Path, available_mb: int) -> None:
    path.write_text(f"MemAvailable: {available_mb * 1024} kB\n", encoding="utf-8")


def _stub_sysconf(monkeypatch: pytest.MonkeyPatch, values: dict[str, int]) -> None:
    """Stub ``os.sysconf`` and ``os.sysconf_names`` portably: both may be
    absent on the host running the tests (Windows), hence raising=False."""
    monkeypatch.setattr(os, "sysconf_names", dict.fromkeys(values, 1), raising=False)

    def fake_sysconf(name: str) -> int:
        return values[name]

    monkeypatch.setattr(os, "sysconf", fake_sysconf, raising=False)


def test_proc_meminfo_wins_over_a_differing_sysconf_value(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Linux reads MemAvailable first (the recipes' source, verbatim), even
    where sysconf would report a different number: on this host
    SC_AVPHYS_PAGES tracks free pages, a systematically smaller figure."""
    proc = tmp_path / "meminfo"
    _write_meminfo(proc, 2048)
    monkeypatch.setattr(worker_count, "PROC_MEMINFO", proc)
    _stub_sysconf(monkeypatch, {"SC_AVPHYS_PAGES": 10, "SC_PAGE_SIZE": 4096})
    assert worker_count.available_memory_bytes() == 2048 * MB


def test_absent_proc_meminfo_falls_through_to_sysconf(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(worker_count, "PROC_MEMINFO", tmp_path / "missing-meminfo")
    _stub_sysconf(monkeypatch, {"SC_AVPHYS_PAGES": 10, "SC_PAGE_SIZE": 4096})
    assert worker_count.available_memory_bytes() == 10 * 4096


def test_a_failing_sysconf_with_no_meminfo_degrades_without_raising(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(worker_count, "PROC_MEMINFO", tmp_path / "missing-meminfo")
    monkeypatch.setattr(
        os, "sysconf_names", {"SC_AVPHYS_PAGES": 1, "SC_PAGE_SIZE": 2}, raising=False
    )

    def fake_sysconf(name: str) -> int:
        raise OSError("sysconf unavailable")

    monkeypatch.setattr(os, "sysconf", fake_sysconf, raising=False)
    assert worker_count.available_memory_bytes() is None


def test_sysconf_names_missing_the_key_never_calls_sysconf(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Membership gate: the key being absent from sysconf_names must stop
    the probe before sysconf is ever called."""
    monkeypatch.setattr(worker_count, "PROC_MEMINFO", tmp_path / "missing-meminfo")
    monkeypatch.setattr(os, "sysconf_names", {}, raising=False)

    def exploding_sysconf(name: str) -> int:
        raise AssertionError("sysconf called despite the missing key")

    monkeypatch.setattr(os, "sysconf", exploding_sysconf, raising=False)
    assert worker_count.available_memory_bytes() is None


@pytest.mark.parametrize(("pages", "page_size"), [(-1, -1), (0, -1), (-1, 4096)])
def test_invalid_sysconf_values_degrade_to_none(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, pages: int, page_size: int
) -> None:
    monkeypatch.setattr(worker_count, "PROC_MEMINFO", tmp_path / "missing-meminfo")
    _stub_sysconf(monkeypatch, {"SC_AVPHYS_PAGES": pages, "SC_PAGE_SIZE": page_size})
    assert worker_count.available_memory_bytes() is None


def test_no_sysconf_host_without_meminfo_falls_through_to_windows(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Windows has neither ``os.sysconf`` nor ``os.sysconf_names``; with no
    readable meminfo either, the guard must precede any access to either
    attribute and the chain must reach the Windows branch. Removing the
    hasattr guards fails here with AttributeError."""
    monkeypatch.setattr(worker_count, "PROC_MEMINFO", tmp_path / "missing-meminfo")
    monkeypatch.delattr(os, "sysconf", raising=False)
    monkeypatch.delattr(os, "sysconf_names", raising=False)
    monkeypatch.setattr(worker_count, "_available_from_windows", lambda: 4242)
    assert worker_count.available_memory_bytes() == 4242


def test_sysconf_present_but_sysconf_names_absent_never_calls_sysconf(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The second guard shape: ``os.sysconf`` exists but ``os.sysconf_names``
    does not. The ``or not hasattr(os, "sysconf_names")`` clause must
    short-circuit before sysconf_names is accessed and before sysconf is
    called; the chain then falls through to the Windows branch."""
    monkeypatch.setattr(worker_count, "PROC_MEMINFO", tmp_path / "missing-meminfo")

    def exploding_sysconf(name: str) -> int:
        raise AssertionError("sysconf called despite sysconf_names being absent")

    monkeypatch.setattr(os, "sysconf", exploding_sysconf, raising=False)
    monkeypatch.delattr(os, "sysconf_names", raising=False)
    monkeypatch.setattr(worker_count, "_available_from_windows", lambda: 4242)
    assert worker_count.available_memory_bytes() == 4242


def test_no_sysconf_and_no_meminfo_degrades_to_none_without_raising(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("NARRE_E2E_ATTACH", raising=False)
    monkeypatch.setattr(worker_count, "PROC_MEMINFO", tmp_path / "missing-meminfo")
    monkeypatch.delattr(os, "sysconf", raising=False)
    monkeypatch.delattr(os, "sysconf_names", raising=False)
    assert worker_count.available_memory_bytes() is None
    assert worker_count.worker_count("test", "") == 1


def test_a_windows_shaped_host_without_any_probe_degrades_without_raising(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(worker_count, "PROC_MEMINFO", tmp_path / "missing-meminfo")
    monkeypatch.delattr(os, "sysconf", raising=False)
    monkeypatch.delattr(os, "sysconf_names", raising=False)
    monkeypatch.setattr(os, "name", "nt")
    assert worker_count.available_memory_bytes() is None


def test_the_real_probe_names_are_the_sysconf_names_that_exist() -> None:
    """The available-pages key is ``SC_AVPHYS_PAGES`` (verified against
    ``os.sysconf_names``; there is no ``SC_AVAIL_PHYS``). Naming the wrong
    constant must fail here loudly instead of silently sizing off-Linux
    hosts at one worker forever.

    Controller ruling (2026-12-13 review): the membership assertion is
    scoped to Linux, where the key must exist. On other hosts a missing
    key is legitimate — the probe falls through safely — so only
    degradation without raising is asserted there."""
    assert worker_count.SYS_CONF_AVAILABLE_PAGES == "SC_AVPHYS_PAGES"
    assert worker_count.SYS_CONF_PAGE_SIZE == "SC_PAGE_SIZE"
    assert "SC_AVAIL_PHYS" not in worker_count.SYS_CONF_KEYS
    if sys.platform == "linux" and hasattr(os, "sysconf_names"):
        for key in worker_count.SYS_CONF_KEYS:
            assert key in os.sysconf_names
    else:
        result = worker_count.available_memory_bytes()
        assert result is None or (isinstance(result, int) and result >= 0)


def test_the_real_helper_matches_head_threshold_logic_on_this_host(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Recompute the old ``test`` recipe's count from /proc/meminfo and
    require the real helper to produce the same count from the same text.

    The live file is read exactly once into a tmp_path snapshot and the
    helper is pointed at the snapshot, so MemAvailable cannot swing
    between the expected-value read and the helper's read (the sampling
    race a live re-read would flake on near a threshold under load). The
    unmocked live probe stays covered by
    test_the_real_probe_returns_a_non_negative_int_or_none."""
    proc = worker_count.PROC_MEMINFO
    if not proc.exists():
        pytest.skip("no /proc/meminfo on this host")
    text = proc.read_text(encoding="utf-8")
    snapshot = tmp_path / "meminfo"
    snapshot.write_text(text, encoding="utf-8")
    monkeypatch.setattr(worker_count, "PROC_MEMINFO", snapshot)
    monkeypatch.delenv("NARRE_E2E_ATTACH", raising=False)
    available_kib = None
    for line in text.splitlines():
        if line.startswith("MemAvailable:"):
            available_kib = int(line.split()[1])
            break
    assert available_kib is not None
    available_mb = available_kib // 1024
    expected = 4 if available_mb >= 4000 else 2 if available_mb >= 2000 else 1
    cores = os.cpu_count()
    if cores is not None:
        expected = min(expected, cores)
    assert worker_count.available_memory_bytes() == available_kib * 1024
    assert worker_count.worker_count("test", "") == expected


def test_the_real_probe_returns_a_non_negative_int_or_none() -> None:
    result = worker_count.available_memory_bytes()
    assert result is None or (isinstance(result, int) and result >= 0)


def test_public_api_returns_the_e2e_attached_echo_decision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``scripts.e2e_run`` imports resolve_workers/echo_text publicly: attached
    beats an explicit count, the decision is not explicit, the recipes'
    string verbatim."""
    monkeypatch.setenv("NARRE_E2E_ATTACH", "http://127.0.0.1:8000")
    decision = worker_count.resolve_workers("e2e", "2")
    assert decision.workers == 0
    assert decision.attached_value == "http://127.0.0.1:8000"
    assert decision.explicit is False
    assert worker_count.echo_text("e2e", decision) == (
        "E2E attached at http://127.0.0.1:8000 on -n 0"
    )
    test_decision = worker_count.resolve_workers("test", "2")
    assert worker_count.echo_text("test", test_decision) == (
        "tests serial on the attached instance"
    )


def test_public_api_returns_the_e2e_explicit_echo_decision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("NARRE_E2E_ATTACH", raising=False)
    decision = worker_count.resolve_workers("e2e", "3")
    assert decision.workers == 3
    assert decision.explicit is True
    assert worker_count.echo_text("e2e", decision) == "E2E on 3 worker(s)"


def test_public_api_returns_the_e2e_auto_echo_decision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_probes(monkeypatch, 6000 * MB, 16)
    decision = worker_count.resolve_workers("e2e", "")
    assert decision.workers == 2
    assert decision.available_mb == 6000
    assert decision.explicit is False
    assert worker_count.echo_text("e2e", decision) == "E2E on 2 worker(s); 6000 MB available"


def test_cli_prints_the_count_on_stdout_and_echoes_on_stderr(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("NARRE_E2E_ATTACH", raising=False)
    assert worker_count.main(["--mode", "test", "--workers", "2"]) == 0
    captured = capsys.readouterr()
    assert captured.out == "2\n"
    assert captured.err == "tests on 2 worker(s)\n"


def test_cli_auto_sizing_echoes_the_available_memory(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _stub_probes(monkeypatch, 6000 * MB, 16)
    assert worker_count.main(["--mode", "test", "--workers", ""]) == 0
    captured = capsys.readouterr()
    assert captured.out == "4\n"
    assert captured.err == "tests on 4 worker(s); 6000 MB available\n"


def test_cli_attached_echo_names_the_instance(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("NARRE_E2E_ATTACH", "http://127.0.0.1:8000")
    assert worker_count.main(["--mode", "e2e", "--workers", "2"]) == 0
    captured = capsys.readouterr()
    assert captured.out == "0\n"
    assert captured.err == "E2E attached at http://127.0.0.1:8000 on -n 0\n"


def test_cli_rejects_an_unparseable_count_without_printing_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("NARRE_E2E_ATTACH", raising=False)
    assert worker_count.main(["--mode", "test", "--workers", "banana"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""

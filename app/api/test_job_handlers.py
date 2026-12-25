"""The lane's handler assembly: duplicate kinds refuse before the worker starts.

``_job_handlers`` merges the kernel's handler module and every registered
capability's ``jobs.py`` in registry order. Two sources registering the same kind
is an assembly bug: the merge refuses by name, naming both registering modules,
before any job starts.
"""

from logging import WARNING
from sys import modules
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from app.api import main
from app.kernel.embeddings.jobs import handlers as kernel_handlers

if TYPE_CHECKING:
    from pathlib import Path

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.kernel.jobs.models import Job


async def _alpha(session: AsyncSession, job: Job) -> dict[str, object]:
    return {"from": "alpha"}


async def _beta(session: AsyncSession, job: Job) -> dict[str, object]:
    return {"from": "beta"}


def _seed_job_module(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    names: tuple[str, ...],
    handlers: dict[str, object],
) -> None:
    for name in names:
        (tmp_path / name).mkdir()
        (tmp_path / name / "jobs.py").touch()
    monkeypatch.setitem(
        modules,
        f"app.capabilities.{names[0]}.jobs",
        SimpleNamespace(handlers=handlers),
    )
    monkeypatch.setattr(
        main,
        "REGISTERED",
        tuple(SimpleNamespace(id=name, needs=()) for name in names),
    )
    monkeypatch.setattr(main, "CAPABILITIES", tmp_path)


def test_duplicate_job_kinds_between_capabilities_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, handler in (("alpha", _alpha), ("beta", _beta)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "jobs.py").touch()
        monkeypatch.setitem(
            modules, f"app.capabilities.{name}.jobs", SimpleNamespace(handlers={"shared": handler})
        )
    monkeypatch.setattr(
        main,
        "REGISTERED",
        (
            SimpleNamespace(id="alpha", needs=()),
            SimpleNamespace(id="beta", needs=()),
        ),
    )
    monkeypatch.setattr(main, "CAPABILITIES", tmp_path)

    with pytest.raises(RuntimeError) as refused:
        main._job_handlers()  # pyright: ignore[reportPrivateUsage]

    message = str(refused.value)
    assert "duplicate job kind 'shared'" in message
    assert "app.capabilities.alpha.jobs" in message
    assert "app.capabilities.beta.jobs" in message


def test_a_capability_reusing_a_kernel_job_kind_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kind = next(iter(kernel_handlers))
    _seed_job_module(tmp_path, monkeypatch, ("alpha",), {kind: _alpha})

    with pytest.raises(RuntimeError) as refused:
        main._job_handlers()  # pyright: ignore[reportPrivateUsage]

    message = str(refused.value)
    assert f"duplicate job kind {kind!r}" in message
    assert "app.kernel.embeddings.jobs" in message
    assert "app.capabilities.alpha.jobs" in message


def test_a_single_registration_stays_silent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _seed_job_module(tmp_path, monkeypatch, ("alpha",), {"only": _alpha})

    with caplog.at_level(WARNING, logger="narrare"):
        handlers = main._job_handlers()  # pyright: ignore[reportPrivateUsage]

    # The kernel base rides every assembly; the capability adds its own kind.
    assert handlers == {**kernel_handlers, "only": _alpha}
    assert caplog.text == ""


def test_unregistered_capability_jobs_are_not_registered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        main,
        "REGISTERED",
        tuple(capability for capability in main.REGISTERED if capability.id != "knowledge"),
    )

    assert main._job_handlers() == kernel_handlers  # pyright: ignore[reportPrivateUsage]


async def test_duplicate_job_kind_refuses_before_the_worker_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kind = next(iter(kernel_handlers))
    _seed_job_module(tmp_path, monkeypatch, ("alpha",), {kind: _alpha})
    started: list[bool] = []

    async def ready(_database_url: str) -> None:
        return None

    async def start_worker(_app: object, _handlers: object) -> None:
        started.append(True)

    async def stop_worker(_app: object) -> None:
        return None

    monkeypatch.setattr(main, "verify_database_ready", ready)
    monkeypatch.setattr(main, "validate_configuration", lambda: None)
    monkeypatch.setattr(main, "start_worker", start_worker)
    monkeypatch.setattr(main, "stop_worker", stop_worker)

    with pytest.raises(RuntimeError, match="duplicate job kind"):
        async with main.lifespan(main.app):
            pass
    assert started == []

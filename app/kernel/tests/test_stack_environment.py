"""The stack owns the E2E cache flag; a caller's extras cannot turn it off.

``run_stack(env=...)`` exists so a capability can point a provider at a
test-owned stand-in. The cache flag is not such a boundary: with it off, the
sweep's repeated hard navigations revalidate the whole dev graph again and
Chromium loses module bodies (#634, PR #642's review). It is written after the
extras for that reason.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.kernel.testing import stack

if TYPE_CHECKING:
    import pytest


def test_a_callers_env_cannot_turn_off_the_cache_flag() -> None:
    environment = stack._environment(  # pyright: ignore[reportPrivateUsage]  what the stack builds
        "narrare_v2_test", {"NARRE_E2E_NO_HTTP_CACHE": "0"}
    )
    assert environment["NARRE_E2E_NO_HTTP_CACHE"] == "1"


def test_an_attached_environment_names_the_shared_interchange_mount(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(stack, "ATTACH", True)
    monkeypatch.setenv(stack.ATTACH_INTERCHANGE_HOST_ENV, "/srv/shared-archives")
    monkeypatch.delenv(stack.ATTACH_INTERCHANGE_CONTAINER_ENV, raising=False)

    environment = stack._environment("narrare_v2_test", None)  # pyright: ignore[reportPrivateUsage]

    assert environment[stack.ATTACH_INTERCHANGE_HOST_ENV] == "/srv/shared-archives"
    assert environment[stack.ATTACH_INTERCHANGE_CONTAINER_ENV] == "/archives"


def test_an_attached_environment_never_invents_a_host_interchange_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(stack, "ATTACH", True)
    monkeypatch.delenv(stack.ATTACH_INTERCHANGE_HOST_ENV, raising=False)
    monkeypatch.delenv(stack.ATTACH_INTERCHANGE_CONTAINER_ENV, raising=False)

    environment = stack._environment("narrare_v2_test", None)  # pyright: ignore[reportPrivateUsage]

    assert environment[stack.ATTACH_INTERCHANGE_HOST_ENV] == ""
    assert stack.attached_interchange_roots(environment) is None


def test_attached_interchange_roots_map_host_into_container() -> None:
    mounted = stack.attached_interchange_roots(
        {
            stack.ATTACH_INTERCHANGE_HOST_ENV: "/srv/shared",
            stack.ATTACH_INTERCHANGE_CONTAINER_ENV: "/srv/narrare/archives",
        }
    )

    assert mounted is not None
    assert tuple(str(path) for path in mounted) == ("/srv/shared", "/srv/narrare/archives")

"""Seed an installed E2E instance through the product's own HTTP doors.

Capability E2E suites each carried a copy of the install sequence and the
writing-API factories. The helpers here own that shared plumbing, while the
calling capability keeps its database name, client timeout, answers overrides
and its own capability-specific helpers. Every helper takes the
``httpx.Client`` and the wizard answers explicitly: this module imports no
capability and reads no stack URL.

The normalized contract returns the created record as JSON and raises through
``raise_for_status()``. Where a suite historically made a different contract
explicit, the helper names it as a parameter: ``shape="id"`` asserts the
exact 201 status and returns the created id, and ``status_check="exact"``
asserts the setup and settings status codes instead of raising.
"""

from typing import TYPE_CHECKING, Any, Literal, TypedDict, overload

if TYPE_CHECKING:
    from collections.abc import Mapping

    import httpx

ReturnShape = Literal["record", "id"]
StatusCheck = Literal["raise", "exact"]


class SetupAnswers(TypedDict):
    """The blank path's complete set of wizard answers."""

    novel_title: str
    genre: str
    target_words: int
    author_typology: str
    dramatic_form: str
    ai_role: str
    canon_strictness: int


# The blank path's known answers — the wizard's step-1 defaults and one of
# each settings vocabulary, so the installed instance is a real, complete one.
SETUP_ANSWERS: SetupAnswers = {
    "novel_title": "Das Atelier-Buch",
    "genre": "Literarische Belletristik",
    "target_words": 65000,
    "author_typology": "plantser",
    "dramatic_form": "three-act",
    "ai_role": "lektor",
    "canon_strictness": 3,
}


def complete_setup(
    client: httpx.Client,
    answers: Mapping[str, Any],
    *,
    status_check: StatusCheck = "raise",
) -> dict[str, Any]:
    """The one POST that installs the instance; return the provisioning facts.

    The seeding states the no-AI way forward, then switches it off — restoring
    the flag-false state every suite family assumes. A suite wanting the
    disabled state PATCHes true itself. The caller supplies the answers so a
    suite with different wizard data keeps that data in its own helper.
    """
    response = client.post("/api/setup", json={**answers, "ai_disabled": True})
    if status_check == "exact":
        _expect_status(response, 201)
    else:
        response.raise_for_status()
    switched = client.patch("/api/settings", json={"locale": None, "ai_disabled": False})
    if status_check == "exact":
        _expect_status(switched, 200)
    else:
        switched.raise_for_status()
    result: dict[str, Any] = response.json()
    if result["novel_title"] != answers["novel_title"]:
        raise AssertionError(
            f"setup returned novel_title {result['novel_title']!r}, "
            f"expected {answers['novel_title']!r}"
        )
    return result


def _expect_status(response: httpx.Response, expected: int) -> None:
    if response.status_code != expected:
        raise AssertionError(response.text)


def delete_novel(client: httpx.Client, novel_id: str) -> None:
    """Delete one book through the writing API — the setup cleanup door."""
    client.delete(f"/api/writing/novels/{novel_id}").raise_for_status()


def _created(response: httpx.Response, shape: ReturnShape) -> dict[str, Any] | str:
    if shape == "id":
        _expect_status(response, 201)
    else:
        response.raise_for_status()
    record: dict[str, Any] = response.json()
    if shape == "id":
        return str(record["id"])
    return record


@overload
def create_novel(
    client: httpx.Client,
    title: str,
    *,
    genre: str | None = None,
    blurb: str | None = None,
    target_words: int | None = None,
    shape: Literal["record"] = "record",
) -> dict[str, Any]: ...


@overload
def create_novel(
    client: httpx.Client,
    title: str,
    *,
    genre: str | None = None,
    blurb: str | None = None,
    target_words: int | None = None,
    shape: Literal["id"],
) -> str: ...


def create_novel(
    client: httpx.Client,
    title: str,
    *,
    genre: str | None = None,
    blurb: str | None = None,
    target_words: int | None = None,
    shape: ReturnShape = "record",
) -> dict[str, Any] | str:
    """Seed one book through the writing API — the shelf's own create door."""
    body: dict[str, Any] = {"title": title}
    if genre is not None:
        body["genre"] = genre
    if blurb is not None:
        body["blurb"] = blurb
    if target_words is not None:
        body["target_words"] = target_words
    response = client.post("/api/writing/novels", json=body)
    return _created(response, shape)


@overload
def create_chapter(
    client: httpx.Client,
    novel_id: str,
    title: str = "",
    *,
    shape: Literal["record"] = "record",
) -> dict[str, Any]: ...


@overload
def create_chapter(
    client: httpx.Client,
    novel_id: str,
    title: str = "",
    *,
    shape: Literal["id"],
) -> str: ...


def create_chapter(
    client: httpx.Client,
    novel_id: str,
    title: str = "",
    *,
    shape: ReturnShape = "record",
) -> dict[str, Any] | str:
    """Seed one chapter under the book through the writing API."""
    response = client.post(f"/api/writing/novels/{novel_id}/chapters", json={"title": title})
    return _created(response, shape)


@overload
def write_scene(
    client: httpx.Client,
    chapter_id: str,
    body: str,
    *,
    title: str | None = None,
    setting: str | None = None,
    story_time: str | None = None,
    shape: Literal["record"] = "record",
) -> dict[str, Any]: ...


@overload
def write_scene(
    client: httpx.Client,
    chapter_id: str,
    body: str,
    *,
    title: str | None = None,
    setting: str | None = None,
    story_time: str | None = None,
    shape: Literal["id"],
) -> str: ...


def write_scene(
    client: httpx.Client,
    chapter_id: str,
    body: str,
    *,
    title: str | None = None,
    setting: str | None = None,
    story_time: str | None = None,
    shape: ReturnShape = "record",
) -> dict[str, Any] | str:
    """Write one prose scene under the chapter through the writing API."""
    payload: dict[str, Any] = {"body": body}
    if title is not None:
        payload["title"] = title
    if setting is not None:
        payload["setting"] = setting
    if story_time is not None:
        payload["story_time"] = story_time
    response = client.post(f"/api/writing/chapters/{chapter_id}/scenes", json=payload)
    return _created(response, shape)

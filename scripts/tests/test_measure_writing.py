"""Unit tests for the maintainer measurement tool (no browser, stack or database)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, ClassVar, cast

import pytest

from scripts import measure_writing as mw

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path
    from uuid import UUID


def test_word_band_and_structured_body() -> None:
    numbers = (9_999, 10_000, 49_999, 50_000, 99_999, 100_000)
    expected = ["short", "novella", "novella", "novel", "novel", "epic"]
    assert [mw.word_band(n) for n in numbers] == expected
    body = mw.structured_body(1_000)
    assert len(body.split()) == 1_000
    assert "\n\n" in body and body.startswith("Silbe0 ")
    assert mw.structured_body(0) == ""
    prefixed = mw.structured_body(1_000, "Szene-2-1-")
    assert len(prefixed.split()) == 1_000
    assert prefixed.startswith("Szene-2-1-Silbe0 ")
    assert prefixed.split() != body.split() and prefixed.split()[1:] == body.split()[1:]
    assert prefixed.count("\n\n") == body.count("\n\n")
    assert mw.structured_body(0, "Szene-2-1-") == ""


def test_text_fields_counts_nested_body_and_text_bytes() -> None:
    fields = mw.text_fields({"body": "abc", "nested": [{"text": "é"}], "other": "x"})
    assert fields == (2, len(b"abc") + len("é".encode()))
    assert mw.text_fields("scalar") == (0, 0)


def test_digest_is_stable_for_text_and_canonical_json() -> None:
    assert mw.digest("abc") == hashlib.sha256(b"abc").hexdigest()
    expected = json.dumps(
        {"b": 1, "a": 2}, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    assert mw.digest({"a": 2, "b": 1}) == hashlib.sha256(expected.encode()).hexdigest()


def test_variant_dir_refuses_existing_directory(tmp_path: Path) -> None:
    target = mw.variant_dir(str(tmp_path), "before")
    assert target == tmp_path / "before" and not target.exists()
    target.mkdir()
    with pytest.raises(FileExistsError):
        mw.variant_dir(str(tmp_path), "before")
    with pytest.raises(ValueError):
        mw.variant_dir(str(tmp_path), "../escape")
    with pytest.raises(ValueError):
        mw.variant_dir(str(tmp_path), "")


class FakeResponse:
    def __init__(self, payload: Any = None, *, error: Exception | None = None) -> None:
        self.payload = payload
        self.error = error

    def raise_for_status(self) -> None:
        if self.error is not None:
            raise self.error

    def json(self) -> Any:
        return self.payload


class FakeHTTP:
    def __init__(self, get_result: Any = None, post_result: Any = None) -> None:
        self.get_result = get_result
        self.post_result = post_result
        self.gets: list[str] = []
        self.posts: list[tuple[str, dict[str, Any]]] = []

    def get(self, path: str) -> Any:
        self.gets.append(path)
        return self.get_result

    def post(self, path: str, **kwargs: Any) -> Any:
        self.posts.append((path, kwargs))
        return self.post_result


def test_get_json_returns_payload_and_surfaces_http_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mw, "HTTP", FakeHTTP(FakeResponse({"ok": 1})))
    assert mw.get_json("/api/example") == {"ok": 1}
    monkeypatch.setattr(mw, "HTTP", FakeHTTP(FakeResponse(error=RuntimeError("boom"))))
    with pytest.raises(RuntimeError, match="boom"):
        mw.get_json("/api/example")


class FakeEventPage:
    def __init__(self) -> None:
        self.handlers: dict[str, Any] = {}

    def on(self, event: str, handler: Any) -> None:
        self.handlers[event] = handler


class FakeRequest:
    def __init__(self, url: str, method: str = "GET") -> None:
        self.url = url
        self.method = method


class FakeBrowserResponse:
    def __init__(
        self,
        request: FakeRequest,
        body: bytes = b"",
        *,
        content_type: str | None = "application/json",
        status: int = 200,
        body_error: Exception | None = None,
    ) -> None:
        self.request = request
        self._body = body
        self.headers = {} if content_type is None else {"content-type": content_type}
        self.status = status
        self.body_error = body_error

    def body(self) -> bytes:
        if self.body_error is not None:
            raise self.body_error
        return self._body


def test_capture_records_requests_responses_text_fields_and_api_details() -> None:
    page = FakeEventPage()
    capture = mw.Capture(cast("Any", page))
    base_req = FakeRequest("http://localhost/static.js")
    base_resp = FakeBrowserResponse(base_req, body_error=RuntimeError("late"))
    private_capture = cast("Any", capture)
    private_capture._request(base_req)
    private_capture._response(base_resp)
    assert capture.reqs == [] and capture.resps == []

    capture.start()
    page.handlers["request"](base_req)
    page.handlers["response"](base_resp)
    page.handlers["requestfinished"](base_req)

    second_req = FakeRequest("http://localhost/api/writing/scenes/1?x=1", method="POST")
    page.handlers["request"](second_req)
    json_body = b'{"body":"abc","nested":[{"text":"\xc3\xa9"}]}'
    json_resp = FakeBrowserResponse(second_req, json_body)
    page.handlers["response"](json_resp)

    third_req = FakeRequest("http://localhost/plain")
    page.handlers["request"](third_req)
    text_resp = FakeBrowserResponse(third_req, b"plain", content_type=None)
    page.handlers["response"](text_resp)

    fourth_req = FakeRequest("http://localhost/broken")
    page.handlers["request"](fourth_req)
    broken_resp = FakeBrowserResponse(fourth_req, b"{", content_type="application/json")
    page.handlers["response"](broken_resp)

    metrics = capture.stop()
    assert metrics["requests"] == 4
    assert metrics["responses"] == 4
    assert metrics["response_bytes"] == len(json_body) + len(b"plain") + 1
    assert metrics["network_text_fields"] == 2
    assert metrics["network_text_field_bytes"] == len(b"abc") + len("é".encode())
    assert metrics["api_requests"] == [
        {
            "method": "POST",
            "path": "/api/writing/scenes/1",
            "status": 200,
            "bytes": len(json_body),
            "text_fields": 2,
            "text_field_bytes": len(b"abc") + len("é".encode()),
        }
    ]
    page.handlers["request"](FakeRequest("http://localhost/ignored"))
    assert len(capture.reqs) == 4


class FakeWaitPage:
    def __init__(self, pending_script: Sequence[bool] | None = None) -> None:
        self.waits: list[int] = []
        self.pending_script = list(pending_script or [])
        self.wait_for_function_calls: list[tuple[str, Any, int, str]] = []

    def wait_for_timeout(self, ms: int) -> None:
        self.waits.append(ms)

    def wait_for_function(
        self,
        expression: str,
        *,
        arg: Any,
        timeout: int,
        polling: str,
    ) -> None:
        self.wait_for_function_calls.append((expression, arg, timeout, polling))


def test_settle_waits_for_quiet_and_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [0.0]
    monkeypatch.setattr(mw.time, "monotonic", lambda: now[0])
    page = FakeWaitPage()
    capture = SimpleNamespace(pending={"req"})

    def step(ms: int) -> None:
        page.waits.append(ms)
        now[0] += ms / 1000
        if len(page.waits) == 2:
            capture.pending = set()

    page.wait_for_timeout = cast("Any", step)
    mw.settle(cast("Any", page), cast("Any", capture), idle_ms=100, timeout=1.0)
    assert now[0] < 1.0 and len(page.waits) >= 4

    now[0] = 0.0
    page.waits.clear()
    capture_timeout = SimpleNamespace(pending={"always"})

    def step_timeout(ms: int) -> None:
        page.waits.append(ms)
        now[0] += ms / 1000

    page.wait_for_timeout = cast("Any", step_timeout)
    mw.settle(cast("Any", page), cast("Any", capture_timeout), idle_ms=100, timeout=0.12)
    assert now[0] >= 0.12


def test_wait_js_passes_timeout_and_raf_polling() -> None:
    page = FakeWaitPage()
    mw.wait_js(cast("Any", page), "() => true", 7)
    assert page.wait_for_function_calls == [("() => true", 7, 60000, "raf")]


def test_demo_raw_stats_reports_chapters_all_files_and_longest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mw, "ROOT", tmp_path)
    monkeypatch.setattr(mw, "DEMO_SLUGS", ("demo-one",))
    directory = tmp_path / "app/kernel/interchange/demos/demo-one"
    (directory / "chapters").mkdir(parents=True)
    (directory / "chapters/01.md").write_text("one two\n", encoding="utf-8")
    (directory / "chapters/02.md").write_text("three\n", encoding="utf-8")
    (directory / "kb").mkdir()
    (directory / "kb/note.md").write_text("four five six\n", encoding="utf-8")
    stats = mw.demo_raw_stats()["demo-one"]
    assert stats["chapter_files"] == 2
    assert stats["chapter_chars"] == len("one two\nthree\n")
    assert stats["chapter_words_whitespace"] == 3
    assert stats["all_file_words_whitespace"] == 6
    assert stats["longest_file"] == {"name": "kb/note.md", "chars": 14}


class FakeHelpers:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.patched: list[dict[str, Any]] = []
        self.stored: list[tuple[str, str]] = []
        self.scenes: list[dict[str, Any]] = []
        self.chapters: list[dict[str, Any]] = []
        self.novels: list[dict[str, Any]] = []

    def complete_setup(self) -> dict[str, Any]:
        self.calls.append(("complete_setup", None))
        return {"novel_id": "setup-novel"}

    def delete_novel(self, novel_id: str) -> None:
        self.calls.append(("delete_novel", novel_id))

    def create_novel(self, title: str, **kwargs: Any) -> dict[str, Any]:
        novel = {"id": f"novel-{len(self.novels)}", "title": title, **kwargs}
        self.novels.append(novel)
        return novel

    def create_chapter(self, novel_id: str, title: str) -> dict[str, Any]:
        chapter = {"id": f"chapter-{len(self.chapters)}", "novel_id": novel_id, "title": title}
        self.chapters.append(chapter)
        return chapter

    def write_scene(self, chapter_id: str, body: str, **kwargs: Any) -> dict[str, Any]:
        scene = {
            "id": f"scene-{len(self.scenes)}",
            "chapter_id": chapter_id,
            "body": body,
            **kwargs,
        }
        self.scenes.append(scene)
        return scene

    def patch_scene(self, scene_id: str, **kwargs: Any) -> dict[str, Any]:
        self.patched.append({"scene_id": scene_id, **kwargs})
        return {"id": scene_id}

    def word_body(self, count: int) -> str:
        return " ".join(f"w{i}" for i in range(count))

    def await_stored_body_containing(self, scene_id: str, needle: str, **kwargs: Any) -> None:
        self.stored.append((scene_id, needle))


def test_seed_data_imports_demos_and_builds_synthetic_books(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    helpers = FakeHelpers()
    monkeypatch.setattr(mw, "helpers", helpers)
    monkeypatch.setattr(mw, "DEMO_SLUGS", ("demo-a",))
    monkeypatch.setattr(mw, "SYNTHETIC", (("syn-a", 3),))

    def fake_parse_archive(tree: Any) -> SimpleNamespace:
        return SimpleNamespace(title=f"Title {tree}")

    def fake_demo_tree(slug: str) -> str:
        return f"tree-{slug}"

    def fake_serialize_archive(_archive: Any) -> str:
        return "serialized"

    def fake_zip_bytes(_payload: Any) -> bytes:
        return b"zip-bytes"

    monkeypatch.setattr(mw, "parse_archive", fake_parse_archive)
    monkeypatch.setattr(mw, "demo_tree", fake_demo_tree)
    monkeypatch.setattr(mw, "serialize_archive", fake_serialize_archive)
    monkeypatch.setattr(mw, "zip_bytes", fake_zip_bytes)
    monkeypatch.setattr(mw, "demo_raw_stats", lambda: {"demo-a": {"chapter_words_whitespace": 2}})
    http = FakeHTTP(post_result=FakeResponse({"novel_id": "demo-novel"}))
    monkeypatch.setattr(mw, "HTTP", http)
    books, raw = mw.seed_data()
    assert raw == {"demo-a": {"chapter_words_whitespace": 2}}
    assert books == [
        {"key": "demo-a", "kind": "demo", "title": "Title tree-demo-a", "novel_id": "demo-novel"},
        {
            "key": "syn-a",
            "kind": "synthetic",
            "title": "Messbuch 3",
            "novel_id": "novel-0",
            "requested_words": 3,
            "band": "short",
        },
    ]
    assert helpers.calls[0] == ("complete_setup", None)
    assert helpers.calls[1] == ("delete_novel", "setup-novel")
    assert http.posts[0][0] == "/api/writing/novels/import"
    assert http.posts[0][1]["files"]["archive"][0] == "demo-a.zip"
    assert len(helpers.chapters) == 4 and len(helpers.scenes) == 8
    assert [len(scene["body"].split()) for scene in helpers.scenes] == [1, 1, 1, 0, 0, 0, 0, 0]
    assert [scene["body"] for scene in helpers.scenes[:4]] == [
        "Szene-1-1-w0",
        "Szene-1-2-w0",
        "Szene-2-1-w0",
        "",
    ]
    assert helpers.novels[0]["title"] == "Messbuch 3"
    assert helpers.scenes[0]["title"] == "Szene 1.1"


def test_load_book_state_reads_novel_chapters_scenes_and_keeps_band(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payloads = {
        "/api/writing/novels/n1": {"word_count": 12_000, "chapter_count": 2},
        "/api/writing/novels/n1/chapters": [{"id": "c1"}, {"id": "c2"}],
        "/api/writing/chapters/c1/scenes": [{"id": "s1", "body": "A" * 60}],
        "/api/writing/chapters/c2/scenes": [{"id": "s2", "body": "B" * 60}],
    }

    def fake_get_json(path: str) -> Any:
        return payloads[path]

    monkeypatch.setattr(mw, "get_json", fake_get_json)
    book: dict[str, Any] = {"novel_id": "n1"}
    mw.load_book_state(book)
    assert book["band"] == "novella"
    assert book["target_scene_id"] == "s1" and book["switch_chapter_id"] == "c2"
    assert book["original_body"] == "A" * 60
    assert book["switch_scene_prefix"] == "B" * 48
    second = {"novel_id": "n1", "band": "custom"}
    mw.load_book_state(second)
    assert second["band"] == "custom"


def test_seed_versions_posts_three_labels_and_restores_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    helpers = FakeHelpers()
    monkeypatch.setattr(mw, "helpers", helpers)
    http = FakeHTTP(post_result=FakeResponse())
    monkeypatch.setattr(mw, "HTTP", http)
    book = {"target_scene_id": "scene-1", "original_body": "Original"}
    mw.seed_versions(book)
    assert [call[0] for call in http.posts] == ["/api/writing/scenes/scene-1/versions"] * 3
    assert [call[1]["json"]["label"] for call in http.posts] == [
        "Basis",
        "Zweitfassung",
        "Rueckkehr",
    ]
    assert helpers.patched == [
        {"scene_id": "scene-1", "body": "Original\n\nZweitfassung."},
        {"scene_id": "scene-1", "body": "Original"},
    ]


def test_dataset_snapshot_hashes_order_word_counts_and_version_details(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payloads: dict[str, Any] = {
        "/api/writing/novels": [
            {"id": "n1", "title": "Novel", "word_count": 9, "chapter_count": 1}
        ],
        "/api/writing/novels/n1/chapters": [
            {"id": "c1", "title": "Chapter", "position": 1, "word_count": 9}
        ],
        "/api/writing/chapters/c1/scenes": [
            {"id": "s1", "title": "Scene", "position": 1, "word_count": 9, "body": "Body text"}
        ],
        "/api/writing/scenes/s1/versions": [
            {
                "id": "v1",
                "kind": "manual",
                "label": "First",
                "char_count": 8,
                "is_live": True,
                "content_hash": "abc",
            }
        ],
        "/api/writing/scenes/s1/versions/v1": {"text": "Body text"},
    }

    def fake_get_json(path: str) -> Any:
        return payloads[path]

    monkeypatch.setattr(mw, "get_json", fake_get_json)
    snapshot = mw.dataset_snapshot()
    assert snapshot == {
        "shelf_order": ["Novel"],
        "books": [
            {
                "title": "Novel",
                "word_count": 9,
                "chapter_count": 1,
                "chapters": [
                    {
                        "title": "Chapter",
                        "position": 1,
                        "word_count": 9,
                        "scenes": [
                            {
                                "title": "Scene",
                                "position": 1,
                                "word_count": 9,
                                "body_sha256": mw.digest("Body text"),
                                "versions": [
                                    {
                                        "kind": "manual",
                                        "label": "First",
                                        "char_count": 8,
                                        "is_live": True,
                                        "content_hash": "abc",
                                        "detail_text_sha256": mw.digest("Body text"),
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
        ],
    }


class FakeSyncEngine:
    pass


class FakeAsyncEngine:
    def __init__(self) -> None:
        self.sync_engine = FakeSyncEngine()
        self.disposed = False

    async def dispose(self) -> None:
        self.disposed = True


class FakeSQLRow:
    def __init__(self, unloaded: set[str], text: str | None = None) -> None:
        self.unloaded = unloaded
        if text is not None:
            self.__dict__["text"] = text


class FakeSession:
    async def __aenter__(self) -> FakeSession:
        return self

    async def __aexit__(self, *_args: Any) -> bool:
        return False


class FakeSQLRepository:
    last: ClassVar[FakeSQLRepository | None] = None
    rows: ClassVar[list[FakeSQLRow]] = []

    def __init__(self, session: Any, user_id: Any) -> None:
        self.session = session
        self.user_id = user_id
        FakeSQLRepository.last = self

    async def list_for_scene(self, scene_id: UUID) -> list[FakeSQLRow]:
        return FakeSQLRepository.rows


def test_repo_version_measures_inspects_loaded_text_and_sql(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = FakeAsyncEngine()
    event_log: dict[str, Any] = {"listen": [], "remove": []}

    class FakeEvent:
        def listen(self, target: Any, name: str, callback: Any) -> None:
            event_log["listen"].append((target, name, callback))
            statement = (
                "SELECT scene_versions.text FROM scene_versions"
                if len(event_log["listen"]) == 1
                else "SELECT id, kind FROM scene_versions"
            )
            callback(None, None, statement, [], {})

        def remove(self, target: Any, name: str, callback: Any) -> None:
            event_log["remove"].append((target, name, callback))

    FakeSQLRepository.rows = [
        FakeSQLRow(set(), "héllo"),
        FakeSQLRow({"text"}),
    ]
    monkeypatch.setattr(mw, "event", FakeEvent())

    def fake_engine(_url: str) -> FakeAsyncEngine:
        return engine

    def fake_sessionmaker(*_args: Any, **_kwargs: Any) -> type[FakeSession]:
        return FakeSession

    def fake_inspect(row: FakeSQLRow) -> SimpleNamespace:
        return SimpleNamespace(unloaded=row.unloaded)

    def fake_url_for(database: str) -> str:
        return f"db://{database}"

    monkeypatch.setattr(mw, "create_async_engine", fake_engine)
    monkeypatch.setattr(mw, "async_sessionmaker", fake_sessionmaker)
    monkeypatch.setattr(mw, "SceneVersionRepository", FakeSQLRepository)
    monkeypatch.setattr(mw, "sa_inspect", fake_inspect)
    monkeypatch.setattr(mw.testsupport, "url_for", fake_url_for)
    scene_a = "00000000-0000-0000-0000-000000000001"
    scene_b = "00000000-0000-0000-0000-000000000002"
    result = asyncio.run(mw.repo_version_measures("database", {"a": scene_a, "b": scene_b}))
    assert result["a"] == {
        "rows": 2,
        "repository_loaded_text_fields": 1,
        "repository_loaded_text_bytes": len("héllo".encode()),
        "sql_selects_text_column": True,
        "repository_sql": ["SELECT scene_versions.text FROM scene_versions"],
    }
    assert result["b"]["repository_loaded_text_fields"] == 1
    assert result["b"]["sql_selects_text_column"] is False
    assert result["b"]["repository_sql"] == ["SELECT id, kind FROM scene_versions"]
    assert len(event_log["listen"]) == 2 and len(event_log["remove"]) == 2
    assert engine.disposed is True
    assert FakeSQLRepository.last is not None


def test_environment_hashes_repository_script_and_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mw, "ROOT", tmp_path)
    (tmp_path / "app/capabilities/writing").mkdir(parents=True)
    (tmp_path / "scripts/tests").mkdir(parents=True)
    (tmp_path / "app/capabilities/writing/scene_repository.py").write_text("repo", encoding="utf-8")
    (tmp_path / "scripts/measure_writing.py").write_text("script", encoding="utf-8")
    (tmp_path / "scripts/tests/test_measure_writing.py").write_text("test", encoding="utf-8")
    env = mw.environment()
    assert env["production_sha256"] == {"scene_repository.py": mw.digest("repo")}
    assert env["script_sha256"] == {
        "measure_writing.py": mw.digest("script"),
        "test_measure_writing.py": mw.digest("test"),
    }
    assert env["api_url"] == mw.API_URL and env["web_url"] == mw.WEB_URL
    assert env["viewport"] == "1440x900" and env["locale"] == "de-DE"
    assert isinstance(env["timestamp_utc"], str) and isinstance(env["python"], str)


class FakeElement:
    def __init__(self, page: FakeFlowPage, name: str) -> None:
        self.page = page
        self.name = name

    def wait_for(self, **kwargs: Any) -> None:
        self.page.calls.append(("wait_for", self.name, kwargs))

    def click(self) -> None:
        self.page.calls.append(("click", self.name))

    def locator(self, selector: str) -> FakeElement:
        self.page.calls.append(("locator", selector))
        return FakeElement(self.page, f"{self.name}>{selector}")

    def nth(self, index: int) -> FakeElement:
        self.page.calls.append(("nth", index))
        return self

    def all_inner_texts(self) -> list[str]:
        self.page.calls.append(("all_inner_texts", self.name))
        return ["Book A", "Book B"]

    def count(self) -> int:
        self.page.calls.append(("count", self.name))
        if "version-row" in self.name:
            return 3
        if "version-live-flag" in self.name:
            return 1
        return 0


class FakeKeyboard:
    def __init__(self, page: FakeFlowPage) -> None:
        self.page = page

    def press(self, key: str) -> None:
        self.page.calls.append(("press", key))

    def type(self, text: str) -> None:
        self.page.calls.append(("type", text))


class FakeFlowPage:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.handlers: dict[str, Any] = {}
        self.keyboard = FakeKeyboard(self)
        self.evaluate_result: Any = {"anchor": 3, "focus": 4, "text_len": 10}

    def on(self, event: str, handler: Any) -> None:
        self.handlers[event] = handler

    def set_default_timeout(self, timeout: int) -> None:
        self.calls.append(("timeout", timeout))

    def wait_for_load_state(self, state: str) -> None:
        self.calls.append(("load_state", state))

    def goto(self, url: str, **kwargs: Any) -> None:
        self.calls.append(("goto", url, kwargs))

    def get_by_role(self, role: str, **kwargs: Any) -> FakeElement:
        self.calls.append(("role", role, kwargs))
        return FakeElement(self, f"role:{role}")

    def get_by_test_id(self, test_id: str) -> FakeElement:
        self.calls.append(("test_id", test_id))
        return FakeElement(self, f"test_id:{test_id}")

    def locator(self, selector: str) -> FakeElement:
        self.calls.append(("locator", selector))
        return FakeElement(self, f"locator:{selector}")

    def get_by_text(self, text: str) -> FakeElement:
        self.calls.append(("text", text))
        return FakeElement(self, f"text:{text}")

    def evaluate(self, script: str) -> Any:
        self.calls.append(("evaluate", script))
        return self.evaluate_result


class FlowHooks:
    def __init__(self) -> None:
        self.wait_js: list[tuple[str, Any]] = []
        self.settle: list[Any] = []


@pytest.fixture
def flow_hooks(monkeypatch: pytest.MonkeyPatch) -> FlowHooks:
    hooks = FlowHooks()

    def fake_wait_js(_page: Any, expression: str, arg: Any) -> None:
        hooks.wait_js.append((expression, arg))

    def fake_settle(_page: Any, capture: Any) -> None:
        hooks.settle.append(capture)

    monkeypatch.setattr(mw, "wait_js", fake_wait_js)
    monkeypatch.setattr(mw, "settle", fake_settle)
    return hooks


def test_open_workspace_waits_for_editor_and_drains_requests(
    flow_hooks: FlowHooks,
) -> None:
    page = FakeFlowPage()
    capture = mw.Capture(cast("Any", page))
    mw.open_workspace(cast("Any", page), {"novel_id": "n1"}, capture)
    assert page.calls[0] == (
        "goto",
        f"{mw.WEB_URL}/novels/n1",
        {"wait_until": "domcontentloaded"},
    )
    assert page.calls[1] == ("role", "textbox", {"name": mw.PROSE})
    assert page.calls[2] == ("wait_for", "role:textbox", {"state": "visible"})
    assert not any(call[0] == "load_state" for call in page.calls)
    assert flow_hooks.settle == [capture]
    assert capture.active is True


def test_run_flow_shelf_measures_navigation_and_card_titles(flow_hooks: FlowHooks) -> None:
    page = FakeFlowPage()
    metrics, observed = mw.run_flow(cast("Any", page), {"switch_chapter_id": "c2"}, "shelf")
    assert page.calls[0] == ("timeout", 60000)
    assert ("load_state", "networkidle") in page.calls
    assert ("goto", f"{mw.WEB_URL}/", {"wait_until": "domcontentloaded"}) in page.calls
    assert flow_hooks.wait_js[0][0].startswith("(n) => document.querySelectorAll")
    assert len(flow_hooks.settle) == 1
    assert observed == {"card_titles": ["Book A", "Book B"]}
    assert metrics["requests"] == 0 and metrics["latency_ms"] >= 0


def test_run_flow_chapter_switch_clicks_chapter_and_records_prefix(flow_hooks: FlowHooks) -> None:
    page = FakeFlowPage()
    book = {"novel_id": "n1", "switch_chapter_id": "c2", "switch_scene_prefix": "Neue Szene"}
    metrics, observed = mw.run_flow(cast("Any", page), book, "chapter_switch")
    assert ("nth", 1) in page.calls
    assert ("click", "test_id:tree-chapter-c2>button") in page.calls
    assert len(flow_hooks.settle) == 2
    assert flow_hooks.wait_js[0][1] == "Neue Szene"
    assert observed == {"target_prefix": "Neue Szene"}
    assert metrics["latency_ms"] >= 0


def test_run_flow_version_list_records_rows_and_live_flags(flow_hooks: FlowHooks) -> None:
    page = FakeFlowPage()
    book = {"novel_id": "n1"}
    metrics, observed = mw.run_flow(cast("Any", page), book, "version_list")
    assert ("click", "test_id:version-history-door") in page.calls
    assert observed == {"version_rows": 3, "live_flags": 1}
    assert len(flow_hooks.settle) == 2
    assert flow_hooks.wait_js[0][1] is None
    assert metrics["latency_ms"] >= 0


def test_run_flow_typing_without_zen_types_waits_save_and_restores(
    flow_hooks: FlowHooks, monkeypatch: pytest.MonkeyPatch
) -> None:
    helpers = FakeHelpers()
    monkeypatch.setattr(mw, "helpers", helpers)
    page = FakeFlowPage()
    book = {"novel_id": "n1", "target_scene_id": "s1", "original_body": "Original"}
    metrics, observed = mw.run_flow(cast("Any", page), book, "typing_without_zen")
    assert ("type", mw.TOKEN) in page.calls
    assert ("press", "Control+End") in page.calls
    assert ("text", mw.SAVED) in page.calls
    assert observed == {"cursor": {"anchor": 3, "focus": 4, "text_len": 10}}
    assert helpers.stored == [("s1", mw.TOKEN)]
    assert [entry["body"] for entry in helpers.patched] == ["Original", "Original"]
    assert "entry_latency_ms" not in metrics
    assert metrics["latency_ms"] >= 0
    assert len(flow_hooks.settle) == 2


def test_run_flow_typing_with_zen_presses_f9_and_records_entry_latency(
    flow_hooks: FlowHooks, monkeypatch: pytest.MonkeyPatch
) -> None:
    helpers = FakeHelpers()
    monkeypatch.setattr(mw, "helpers", helpers)
    page = FakeFlowPage()
    book = {"novel_id": "n1", "target_scene_id": "s1", "original_body": "Original"}
    metrics, observed = mw.run_flow(cast("Any", page), book, "typing_with_zen")
    assert ("press", "F9") in page.calls
    assert ("press", "Control+End") in page.calls
    assert ("text", mw.SAVED) not in page.calls
    assert observed["cursor"] == {"anchor": 3, "focus": 4, "text_len": 10}
    assert "entry_latency_ms" in metrics and metrics["entry_latency_ms"] >= 0
    assert len(flow_hooks.wait_js) == 2
    assert "zen-mode" in flow_hooks.wait_js[0][0]
    assert len(flow_hooks.settle) == 2
    assert helpers.stored == [("s1", mw.TOKEN)]


class FakeStack:
    def __enter__(self) -> object:
        return object()

    def __exit__(self, *_args: Any) -> bool:
        return False


class FakeMeasurePage:
    def __init__(self) -> None:
        self.goto_calls: list[str] = []
        self.role_calls: list[tuple[str, Any]] = []

    def goto(self, url: str, **kwargs: Any) -> None:
        self.goto_calls.append(url)

    def get_by_role(self, role: str, **kwargs: Any) -> FakeElement:
        self.role_calls.append((role, kwargs))
        return FakeElement(FakeFlowPage(), f"role:{role}")


class FakeBrowserContext:
    def __init__(self) -> None:
        self.pages: list[FakeMeasurePage] = []
        self.closed = False

    def new_page(self) -> FakeMeasurePage:
        page = FakeMeasurePage()
        self.pages.append(page)
        return page

    def close(self) -> None:
        self.closed = True


class FakeBrowser:
    version = "160.0.8195.19"

    def __init__(self) -> None:
        self.contexts: list[FakeBrowserContext] = []
        self.closed = False

    def new_context(self, **_kwargs: Any) -> FakeBrowserContext:
        context = FakeBrowserContext()
        self.contexts.append(context)
        return context

    def close(self) -> None:
        self.closed = True


class FakeChromium:
    def __init__(self, browser: FakeBrowser) -> None:
        self.browser = browser

    def launch(self) -> FakeBrowser:
        return self.browser


class FakeSyncPlaywright:
    def __init__(self) -> None:
        self.browser = FakeBrowser()
        self.chromium = FakeChromium(self.browser)

    def __enter__(self) -> FakeSyncPlaywright:
        return self

    def __exit__(self, *_args: Any) -> bool:
        return False


class MeasureFakes:
    def __init__(
        self,
        out: str,
        books: list[dict[str, Any]],
        raw_stats: dict[str, dict[str, Any]],
        snapshot: dict[str, Any],
    ) -> None:
        self.out = out
        self.books = books
        self.raw_stats = raw_stats
        self.snapshot = snapshot
        self.stack_calls: list[dict[str, Any]] = []
        self.stop_calls: list[bool] = []
        self.test_db_calls: list[str] = []
        self.get_calls: list[str] = []
        self.load_calls: list[str] = []
        self.seed_calls: list[str] = []
        self.snapshot_calls: list[int] = []
        self.repo_calls: list[tuple[str, dict[str, str]]] = []
        self.flow_calls: list[tuple[str, str]] = []
        self.flow_pages: list[Any] = []
        self.playwrights: list[FakeSyncPlaywright] = []


@pytest.fixture
def measure_fakes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> MeasureFakes:
    books: list[dict[str, Any]] = [
        {
            "key": "demo",
            "kind": "demo",
            "title": "Demo",
            "novel_id": "demo-id",
            "band": "short",
            "target_scene_id": "scene-demo",
        },
        {
            "key": "synthetic",
            "kind": "synthetic",
            "title": "Syn",
            "novel_id": "syn-id",
            "band": "novel",
            "target_scene_id": "scene-syn",
            "requested_words": 50_000,
        },
    ]
    raw_stats = {"demo": {"chapter_words_whitespace": 10, "chapter_chars": 20}}
    snapshot = {"shelf_order": ["Demo", "Syn"], "books": []}
    fakes = MeasureFakes(str(tmp_path), books, raw_stats, snapshot)

    def fake_run_stack(**kwargs: Any) -> FakeStack:
        fakes.stack_calls.append(kwargs)
        return FakeStack()

    def fake_get_json(path: str) -> Any:
        fakes.get_calls.append(path)
        if path.endswith("/demo-id"):
            return {"word_count": 11, "chapter_count": 2}
        return {"word_count": 22, "chapter_count": 3}

    def fake_load_book_state(book: dict[str, Any]) -> None:
        fakes.load_calls.append(str(book["key"]))

    def fake_seed_versions(book: dict[str, Any]) -> None:
        fakes.seed_calls.append(str(book["key"]))

    def fake_dataset_snapshot() -> dict[str, Any]:
        fakes.snapshot_calls.append(1)
        return snapshot

    def fake_environment() -> dict[str, Any]:
        return {
            "script_sha256": {"measure_writing.py": "script", "test_measure_writing.py": "test"}
        }

    async def fake_repo_version_measures(
        database: str, scene_ids: dict[str, str]
    ) -> dict[str, Any]:
        fakes.repo_calls.append((database, dict(scene_ids)))
        return {"demo": {"rows": 1}, "synthetic": {"rows": 2}}

    def fake_run_flow(
        page: Any, book: dict[str, Any], flow: str
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        fakes.flow_calls.append((str(book["key"]), flow))
        fakes.flow_pages.append(page)
        return {"requests": 1, "latency_ms": 2.5, "entry_latency_ms": 1.0}, {"flow": flow}

    def fake_sync_playwright() -> FakeSyncPlaywright:
        instance = FakeSyncPlaywright()
        fakes.playwrights.append(instance)
        return instance

    def fake_stop_shared_web() -> None:
        fakes.stop_calls.append(True)

    def fake_test_database(prefix: str) -> str:
        fakes.test_db_calls.append(prefix)
        return "measure_db"

    monkeypatch.setattr(mw, "run_stack", fake_run_stack)
    monkeypatch.setattr(mw, "stop_shared_web", fake_stop_shared_web)
    monkeypatch.setattr(mw.testsupport, "test_database", fake_test_database)
    monkeypatch.setattr(mw, "seed_data", lambda: (books, raw_stats))
    monkeypatch.setattr(mw, "load_book_state", fake_load_book_state)
    monkeypatch.setattr(mw, "seed_versions", fake_seed_versions)
    monkeypatch.setattr(mw, "dataset_snapshot", fake_dataset_snapshot)
    monkeypatch.setattr(mw, "repo_version_measures", fake_repo_version_measures)
    monkeypatch.setattr(mw, "run_flow", fake_run_flow)
    monkeypatch.setattr(mw, "sync_playwright", fake_sync_playwright)
    monkeypatch.setattr(mw, "environment", fake_environment)
    monkeypatch.setattr(mw, "get_json", fake_get_json)
    return fakes


def test_measure_orchestrates_data_flows_playwright_and_output(
    measure_fakes: MeasureFakes, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = mw.measure("before", measure_fakes.out)
    assert path == tmp_path / "before" / "measurements.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["variant"] == "before"
    assert data["definitions"]["cold"].startswith("fresh browser context")
    assert data["definitions"]["warm"].startswith("same browser context and page")
    assert data["definitions"]["hygiene"] == {
        "typing_advances_updated_at_and_shelf_order": True,
        "same_deterministic_sequence_per_variant": True,
        "workspace_drained_before_capture": True,
        "flow_order_per_book": list(mw.FLOWS),
        "typing_body_restored_between_reps": True,
    }
    assert data["environment"] == {
        "script_sha256": {"measure_writing.py": "script", "test_measure_writing.py": "test"},
        "browser": "160.0.8195.19",
    }
    assert data["data"]["demo_raw_vs_imported"] == measure_fakes.raw_stats
    assert data["data"]["books"] == [
        {
            "key": "demo",
            "kind": "demo",
            "title": "Demo",
            "band": "short",
            "word_count": 11,
            "chapter_count": 2,
            "target_scene_id": "scene-demo",
            "raw_chapter_words": 10,
            "raw_chapter_chars": 20,
            "imported_prose_words": 11,
            "imported_prose_vs_raw_words_delta": 1,
        },
        {
            "key": "synthetic",
            "kind": "synthetic",
            "title": "Syn",
            "band": "novel",
            "word_count": 22,
            "chapter_count": 3,
            "target_scene_id": "scene-syn",
            "requested_words": 50_000,
        },
    ]
    assert measure_fakes.stack_calls == [
        {
            "database": "measure_db",
            "seed_user": False,
            "env": {"NARRE_ALLOW_FAKE": "1", "NARRE_EMBEDDING_PROVIDER": "fake"},
        }
    ]
    assert measure_fakes.stop_calls == [True]
    assert measure_fakes.test_db_calls == ["narrare_v2_measure_writing"]
    assert measure_fakes.get_calls == ["/api/writing/novels/demo-id", "/api/writing/novels/syn-id"]
    assert measure_fakes.load_calls == ["demo", "synthetic"]
    assert measure_fakes.seed_calls == ["demo", "synthetic"]
    assert len(measure_fakes.snapshot_calls) == 2
    assert measure_fakes.repo_calls == [
        ("measure_db", {"demo": "scene-demo", "synthetic": "scene-syn"})
    ]
    assert len(measure_fakes.flow_calls) == 60
    assert measure_fakes.flow_calls[:6] == [("demo", "shelf")] * 6
    assert measure_fakes.flow_calls[-6:] == [("synthetic", "typing_with_zen")] * 6
    cold_page = measure_fakes.flow_pages[0]
    assert measure_fakes.flow_pages[:6] == [cold_page] * 6
    assert measure_fakes.flow_pages[6] is not cold_page
    assert data["verification"] == {
        "content_sha256": mw.digest(measure_fakes.snapshot),
        "snapshot_unchanged_during_run": True,
        "dataset": measure_fakes.snapshot,
    }
    assert data["server_version_list"] == {
        "demo": {"rows": 1},
        "synthetic": {"rows": 2},
    }
    books = data["books"]
    assert set(books) == {"demo", "synthetic"}
    for book_key in ("demo", "synthetic"):
        for flow in mw.FLOWS:
            cell = books[book_key][flow]
            assert cell["cold"]["requests"] == 1
            assert cell["cold"]["observed"] == {"flow": flow}
            assert len(cell["warm"]) == 5
            assert cell["warm"][0]["observed"] == {"flow": flow}
    playwright = measure_fakes.playwrights[0]
    assert playwright.browser.closed is True
    assert len(playwright.browser.contexts) == 1 + len(measure_fakes.books) * len(mw.FLOWS)
    assert all(context.closed for context in playwright.browser.contexts)
    assert all(len(context.pages) == 1 for context in playwright.browser.contexts)
    warmup_page = playwright.browser.contexts[0].pages[0]
    assert warmup_page.goto_calls == [f"{mw.WEB_URL}/"]
    assert warmup_page.role_calls[0][0] == "heading"
    assert os.environ["NARRE_ALLOW_FAKE"] == "1"
    assert os.environ["NARRE_EMBEDDING_PROVIDER"] == "fake"


def test_measure_stops_shared_web_when_seeding_raises(
    measure_fakes: MeasureFakes, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def failing_seed() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
        raise RuntimeError("seed failed")

    monkeypatch.setattr(mw, "seed_data", failing_seed)
    with pytest.raises(RuntimeError, match="seed failed"):
        mw.measure("before", measure_fakes.out)
    assert measure_fakes.stop_calls == [True]
    assert not (tmp_path / "before").exists()


def test_main_parses_args_calls_measure_and_prints_hashes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    measurements = tmp_path / "measurements.json"
    measurements.write_text(
        json.dumps(
            {
                "verification": {"content_sha256": "content-hash"},
                "environment": {
                    "script_sha256": {
                        "measure_writing.py": "script-hash",
                        "test_measure_writing.py": "test-hash",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    calls: list[tuple[str, str]] = []

    def fake_measure(variant: str, out: str) -> Path:
        calls.append((variant, out))
        return measurements

    monkeypatch.setattr(mw, "measure", fake_measure)
    assert mw.main(["--variant", "after", "--out", str(tmp_path)]) == 0
    assert calls == [("after", str(tmp_path))]
    output = capsys.readouterr().out
    assert "content_sha256=content-hash" in output
    assert "script_sha256=script-hash" in output
    assert "test_sha256=test-hash" in output
    with pytest.raises(SystemExit):
        mw.main([])

# Intentional exception, documented for Lane B's <=400 changed-line cap: this compact
# maintainer script keeps its JSON literals and one-line branches; formatter expansion would exceed it.
# fmt: off
# ruff: noqa: E501, E701, E702
"""Measure writing flows before/after a read-path projection (Befund 13); maintainer tool, no gate.
Seeds three bundled demos and deterministic 10k/50k/100k-word synthetic books
(word_body, structured paragraphs), drives real browser flows on the real stack,
and writes raw JSON to <out>/<variant>/measurements.json without overwriting an
existing variant. Measurements, not usage limits. Each flow cold-starts in one fresh
browser context and reuses that same context and page for five warm repetitions.
A workspace whose network does not go quiet before a capture window or at a flow's end
refuses the whole run (`measurement refused:` on stderr, exit 2) instead of recording it.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import platform
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from playwright.sync_api import Page, Request, Response, sync_playwright
from sqlalchemy import event
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.capabilities.writing.e2e import helpers
from app.capabilities.writing.scene_repository import SceneVersionRepository
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.db import testsupport
from app.kernel.interchange import parse_archive, serialize_archive, zip_bytes
from app.kernel.interchange.demos import DEMO_SLUGS, demo_tree
from app.kernel.testing.stack import API_URL, WEB_URL, run_stack, stop_shared_web
from app.kernel.testing.texts import t

SYNTHETIC = (("synthetic-10k", 10_000), ("synthetic-50k", 50_000), ("synthetic-100k", 100_000))
FLOWS = ("shelf", "chapter_switch", "version_list", "typing_without_zen", "typing_with_zen")
TOKEN, PROSE = " Messreihe.", t("writing.workspace.editor.proseLabel")
SAVED, ROOT = t("writing.workspace.foot.saved"), Path(__file__).resolve().parents[1]
HTTP = httpx.Client(base_url=API_URL, timeout=180.0)
def get_json(path: str) -> Any:
    response = HTTP.get(path)
    response.raise_for_status()
    return response.json()
_BANDS = ((10_000, "short"), (50_000, "novella"), (100_000, "novel"))
def word_band(words: int) -> str:
    return next((label for limit, label in _BANDS if words < limit), "epic")
def structured_body(count: int, prefix: str = "") -> str:
    """Exactly count words from word_body split into demo-like paragraphs.
    A whitespace-free prefix decorates the first word so each scene is distinguishable."""
    if count == 0: return ""
    tokens = helpers.word_body(count).split(" ")
    if prefix: tokens[0] = prefix + tokens[0]
    paragraphs: list[str] = []; at = 0
    while at < len(tokens):
        end = min(len(tokens), at + (83, 127, 61)[len(paragraphs) % 3])
        paragraphs.append(" ".join(tokens[at:end])); at = end
    body = "\n\n".join(paragraphs)
    if len(body.split()) != count: raise RuntimeError(f"structured_body built {len(body.split())} words, not {count}")
    return body
def text_fields(value: Any) -> tuple[int, int]:
    """Count body/text string fields and UTF-8 bytes in a JSON payload."""
    count = size = 0; stack: list[Any] = [value]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            mapping = cast("dict[Any, Any]", node)
            for key, item in mapping.items():
                if key in ("body", "text") and isinstance(item, str): count, size = count + 1, size + len(item.encode())
                else: stack.append(item)
        elif isinstance(node, list):
            items = cast("list[Any]", node); stack.extend(items)
    return count, size
def digest(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()
def variant_dir(out: str, variant: str) -> Path:
    allowed = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-"
    if not variant or any(c not in allowed for c in variant): raise ValueError(f"unsafe variant label: {variant!r}")
    path = Path(out) / variant
    if path.exists(): raise FileExistsError(f"refusing to overwrite existing variant directory: {path}")
    return path
class DrainTimeoutError(RuntimeError):
    """The workspace network did not drain; the measurement is refused, never recorded as drained."""
class Capture:
    """Network recorder for one flow window; bodies read when the window closes."""
    active: bool
    reqs: list[Request]
    resps: list[Response]
    started: set[Request]
    pending: set[Request]
    def __init__(self, page: Page, flow: str = "", book: dict[str, Any] | None = None) -> None:
        self.flow, self.book = flow, book or {}; self.active = False; self.reqs = []; self.resps = []; self.started = set(); self.pending = set()
        page.on("request", self._request); page.on("requestfinished", self._done)
        page.on("requestfailed", self._done); page.on("response", self._response)
    def _request(self, request: Request) -> None:
        if self.active: self.reqs.append(request); self.started.add(request); self.pending.add(request)
    def _done(self, request: Request) -> None: self.pending.discard(request)
    def _response(self, response: Response) -> None:
        if self.active and response.request in self.started: self.resps.append(response)
    def start(self) -> None:
        if self.pending: raise DrainTimeoutError(f"capture window opened before the workspace drained: {location('capture_window_start', self.flow, self.book)} requests_still_pending={len(self.pending)} {describe(self)}")
        self.reqs = []; self.resps = []; self.started = set(); self.pending = set(); self.active = True
    def stop(self) -> dict[str, Any]:
        self.active = False; total = fields = field_bytes = 0; api: list[dict[str, Any]] = []
        for response in self.resps:
            body: bytes
            try: body = response.body()
            except Exception: body = b""
            total += len(body); count = chars = 0
            try:
                if "json" in (response.headers.get("content-type") or "") and body:
                    count, chars = text_fields(json.loads(body))
            except ValueError: pass
            fields, field_bytes = fields + count, field_bytes + chars
            request = response.request
            if "/api/" in request.url:
                api.append({"method": request.method, "path": urlsplit(request.url).path, "status": response.status, "bytes": len(body), "text_fields": count, "text_field_bytes": chars})
        return {"requests": len(self.reqs), "responses": len(self.resps), "response_bytes": total, "network_text_fields": fields, "network_text_field_bytes": field_bytes, "api_requests": api}
def settle(page: Page, capture: Capture, idle_ms: int = 300, timeout: float = 8.0) -> bool:
    """Wait until no request is in flight and none started for idle_ms; False when the deadline passes first."""
    deadline, quiet_since, seen = time.monotonic() + timeout, None, len(capture.reqs)
    while time.monotonic() < deadline:
        page.wait_for_timeout(50)
        if capture.pending or len(capture.reqs) != seen: quiet_since, seen = None, len(capture.reqs)
        elif quiet_since is None: quiet_since = time.monotonic()
        elif (time.monotonic() - quiet_since) * 1000 >= idle_ms: return True
    return False
def location(stage: str, flow: str, book: dict[str, Any]) -> str:
    """The fields that place a refusal: stage, flow when known, book by key or else by novel id."""
    return " ".join(f"{key}={value}" for key, value in (("stage", stage), ("flow", flow), ("book", book.get("key") or book.get("novel_id", "-"))) if value)
def describe(capture: Capture) -> str:
    """The requests behind a refusal: up to three pending ones, else the newest that restarted the quiet interval."""
    if capture.pending: return "pending=[" + ", ".join(f"{r.method} {urlsplit(r.url).path}" for r in sorted(capture.pending, key=lambda r: (r.method, r.url))[:3]) + "]"
    if not capture.reqs: return "last_started=none (no request recorded in this window)"
    last = capture.reqs[-1]; return f"last_started={last.method} {urlsplit(last.url).path} (quiet interval restarted within idle_ms)"
def drain(page: Page, capture: Capture, stage: str, flow: str, book: dict[str, Any], timeout: float = 8.0) -> None:
    """Wait for network quiet at one measurement stage; a drain that only ends at its deadline refuses the run."""
    if not settle(page, capture, timeout=timeout):
        raise DrainTimeoutError(f"drain timed out after {timeout}s: {location(stage, flow, book)} requests_still_pending={len(capture.pending)} {describe(capture)}")
def wait_js(page: Page, expression: str, arg: Any) -> None:
    page.wait_for_function(expression, arg=arg, timeout=60000, polling="raf")
def demo_raw_stats() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for slug in DEMO_SLUGS:
        directory = ROOT / "app/kernel/interchange/demos" / slug
        files = sorted(p for p in directory.rglob("*") if p.is_file())
        chapters = sorted((directory / "chapters").glob("*.md"))
        chapter_text = "".join(p.read_text(encoding="utf-8") for p in chapters)
        all_text = "".join(p.read_text(encoding="utf-8") for p in files)
        longest = max(files, key=lambda p: len(p.read_text(encoding="utf-8")))
        out[slug] = {"chapter_files": len(chapters), "chapter_chars": len(chapter_text), "chapter_words_whitespace": len(chapter_text.split()), "all_file_chars": len(all_text), "all_file_words_whitespace": len(all_text.split()), "longest_file": {"name": str(longest.relative_to(directory)), "chars": len(longest.read_text(encoding="utf-8"))}}
    return out
def seed_data() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    helpers.delete_novel(str(helpers.complete_setup()["novel_id"])); books: list[dict[str, Any]] = []
    for slug in DEMO_SLUGS:
        archive = parse_archive(demo_tree(slug)); payload = zip_bytes(serialize_archive(archive))
        response = HTTP.post("/api/writing/novels/import", files={"archive": (f"{slug}.zip", payload, "application/zip")})
        response.raise_for_status(); books.append({"key": slug, "kind": "demo", "title": archive.title, "novel_id": str(response.json()["novel_id"])})
    for key, count in SYNTHETIC:
        novel = helpers.create_novel(f"Messbuch {count}", target_words=count); base, extra = divmod(count, 8); index = 0
        for chapter_number in range(1, 5):
            chapter = helpers.create_chapter(str(novel["id"]), f"Kapitel {chapter_number}")
            for scene_number in range(1, 3):
                words = base + (1 if index < extra else 0); index += 1
                helpers.write_scene(str(chapter["id"]), structured_body(words, f"Szene-{chapter_number}-{scene_number}-"), title=f"Szene {chapter_number}.{scene_number}")
        books.append({"key": key, "kind": "synthetic", "title": novel["title"], "novel_id": str(novel["id"]), "requested_words": count, "band": word_band(count)})
    return books, demo_raw_stats()
def load_book_state(book: dict[str, Any]) -> None:
    novel = get_json(f"/api/writing/novels/{book['novel_id']}")
    chapters = get_json(f"/api/writing/novels/{book['novel_id']}/chapters")
    by_chapter = {c["id"]: get_json(f"/api/writing/chapters/{c['id']}/scenes") for c in chapters}
    first, second = chapters[0], chapters[1]; scene, switch_scene = by_chapter[first["id"]][0], by_chapter[second["id"]][0]
    book.update({"word_count": novel["word_count"], "chapter_count": novel["chapter_count"], "band": book.get("band") or word_band(int(novel["word_count"])), "target_chapter_id": first["id"], "target_scene_id": scene["id"], "original_body": scene["body"], "switch_chapter_id": second["id"], "switch_scene_prefix": switch_scene["body"][:48]})
def seed_versions(book: dict[str, Any]) -> None:
    scene_id, original = book["target_scene_id"], book["original_body"]
    for body, label in ((original, "Basis"), (original + "\n\nZweitfassung.", "Zweitfassung"), (original, "Rueckkehr")):
        if label != "Basis": helpers.patch_scene(scene_id, body=body)
        response = HTTP.post(f"/api/writing/scenes/{scene_id}/versions", json={"label": label}); response.raise_for_status()
def dataset_snapshot() -> dict[str, Any]:
    """Stable content/order/word-count/version-detail facts, without random ids."""
    novels = get_json("/api/writing/novels"); books: list[dict[str, Any]] = []
    for novel in novels:
        chapters: list[dict[str, Any]] = []
        for chapter in get_json(f"/api/writing/novels/{novel['id']}/chapters"):
            scenes: list[dict[str, Any]] = []
            for scene in get_json(f"/api/writing/chapters/{chapter['id']}/scenes"):
                versions: list[dict[str, Any]] = []
                for row in get_json(f"/api/writing/scenes/{scene['id']}/versions"):
                    detail = get_json(f"/api/writing/scenes/{scene['id']}/versions/{row['id']}")
                    versions.append({"kind": row["kind"], "label": row["label"], "char_count": row["char_count"], "is_live": row["is_live"], "content_hash": row["content_hash"], "detail_text_sha256": digest(detail["text"])})
                scenes.append({"title": scene["title"], "position": scene["position"], "word_count": scene["word_count"], "body_sha256": digest(scene["body"]), "versions": versions})
            chapters.append({"title": chapter["title"], "position": chapter["position"], "word_count": chapter["word_count"], "scenes": scenes})
        books.append({"title": novel["title"], "word_count": novel["word_count"], "chapter_count": novel["chapter_count"], "chapters": chapters})
    return {"shelf_order": [n["title"] for n in novels], "books": books}
async def repo_version_measures(database: str, scene_ids: dict[str, str]) -> dict[str, Any]:
    """Call SceneVersionRepository directly and inspect what Postgres loaded."""
    engine = create_async_engine(testsupport.url_for(database))
    try: return await repo_version_measures_on_engine(engine, scene_ids)
    finally: await engine.dispose()
def measure_loaded_versions(rows: Any, statements: list[str]) -> dict[str, Any]:
    loaded = [row for row in rows if "text" not in sa_inspect(row).unloaded]
    loaded_bytes = sum(len(row.__dict__["text"].encode()) for row in loaded)
    return {"rows": len(rows), "repository_loaded_text_fields": len(loaded), "repository_loaded_text_bytes": loaded_bytes, "sql_selects_text_column": any("scene_versions.text" in s for s in statements), "repository_sql": statements}
async def measure_version_read(engine: Any, read: Any) -> dict[str, Any]:
    maker = async_sessionmaker(engine, expire_on_commit=False); statements: list[str] = []
    def record(_c: Any, _cur: Any, stmt: str, *_a: Any) -> None: statements.append(stmt)
    event.listen(engine.sync_engine, "before_cursor_execute", record)
    try:
        async with maker() as session: rows = await read(session)
    finally: event.remove(engine.sync_engine, "before_cursor_execute", record)
    return measure_loaded_versions(rows, statements)
async def repo_version_measures_on_engine(engine: Any, scene_ids: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, scene_id in scene_ids.items():
        async def read_list(session: Any, scene_id: str = scene_id) -> Any:
            return await SceneVersionRepository(session, LOCAL_USER_ID).list_for_scene(UUID(scene_id))
        out[key] = await measure_version_read(engine, read_list)
    return out
def open_workspace(page: Page, book: dict[str, Any], capture: Capture, flow: str = "") -> None:
    capture.start()
    page.goto(f"{WEB_URL}/novels/{book['novel_id']}", wait_until="domcontentloaded")
    page.get_by_role("textbox", name=PROSE).wait_for(state="visible")
    drain(page, capture, "workspace_open", flow, book)
def run_flow(page: Page, book: dict[str, Any], flow: str) -> tuple[dict[str, Any], dict[str, Any]]:
    capture = Capture(page, flow, book); observed: dict[str, Any] = {}; extra: dict[str, Any] = {}; page.set_default_timeout(60000)
    editable = "document.querySelector('[role=textbox][contenteditable=true]')"
    if flow == "shelf":
        page.wait_for_load_state("networkidle")
        capture.start(); start = time.perf_counter(); page.goto(f"{WEB_URL}/", wait_until="domcontentloaded")
        wait_js(page, "(n) => document.querySelectorAll('article h3').length === n", 5)
        latency = (time.perf_counter() - start) * 1000; drain(page, capture, "flow_end", flow, book)
        observed["card_titles"] = page.locator("article h3").all_inner_texts()
    elif flow == "chapter_switch":
        open_workspace(page, book, capture, flow); capture.start(); start = time.perf_counter()
        page.get_by_test_id(f"tree-chapter-{book['switch_chapter_id']}").locator("button").nth(1).click()
        wait_js(page, "(p) => " + editable + "?.textContent?.includes(p)", book["switch_scene_prefix"])
        latency = (time.perf_counter() - start) * 1000; drain(page, capture, "flow_end", flow, book); observed["target_prefix"] = book["switch_scene_prefix"]
    elif flow == "version_list":
        open_workspace(page, book, capture, flow); capture.start(); start = time.perf_counter()
        page.get_by_test_id("version-history-door").click()
        wait_js(page, "() => document.querySelectorAll('[data-testid=version-row]').length === 3", None)
        latency = (time.perf_counter() - start) * 1000; drain(page, capture, "flow_end", flow, book)
        observed = {"version_rows": page.locator('[data-testid="version-row"]').count(), "live_flags": page.locator('[data-testid="version-live-flag"]').count()}
    else:
        helpers.patch_scene(book["target_scene_id"], body=book["original_body"]); open_workspace(page, book, capture, flow); zen = flow == "typing_with_zen"
        capture.start(); start = time.perf_counter()
        if zen:
            page.keyboard.press("F9")
            wait_js(page, "() => !!document.querySelector('[data-testid=zen-mode]') && !!document.querySelector('[data-testid=zen-prose] [role=textbox]')", None)
            extra["entry_latency_ms"] = (time.perf_counter() - start) * 1000
        typing_start = time.perf_counter(); page.get_by_role("textbox", name=PROSE).click(); page.keyboard.press("Control+End"); page.keyboard.type(TOKEN)
        wait_js(page, "(token) => " + editable + "?.textContent?.includes(token)", TOKEN.strip())
        latency = (time.perf_counter() - typing_start) * 1000
        helpers.await_stored_body_containing(book["target_scene_id"], TOKEN, timeout=30.0)
        if not zen: page.get_by_text(SAVED).wait_for(state="visible")
        drain(page, capture, "flow_end", flow, book)
        observed["cursor"] = page.evaluate("() => { const s = window.getSelection(); return s ? {anchor: s.anchorOffset, focus: s.focusOffset, text_len: s.anchorNode ? s.anchorNode.textContent.length : null} : null; }")
        helpers.patch_scene(book["target_scene_id"], body=book["original_body"])
    metrics = capture.stop(); metrics.update(extra); metrics["latency_ms"] = latency
    return metrics, observed
def environment() -> dict[str, Any]:
    return {"timestamp_utc": datetime.now(UTC).isoformat(), "python": sys.version.split()[0], "platform": platform.platform(), "machine": platform.machine(), "cpu_count": os.cpu_count(), "api_url": API_URL, "web_url": WEB_URL, "production_sha256": {"scene_repository.py": digest((ROOT / "app/capabilities/writing/scene_repository.py").read_text(encoding="utf-8"))}, "script_sha256": {"measure_writing.py": digest((ROOT / "scripts/measure_writing.py").read_text(encoding="utf-8")), "test_measure_writing.py": digest((ROOT / "scripts/tests/test_measure_writing.py").read_text(encoding="utf-8"))}, "viewport": "1440x900", "locale": "de-DE"}
def measure(variant: str, out: str) -> Path:
    target = variant_dir(out, variant); os.environ["NARRE_ALLOW_FAKE"] = "1"; os.environ["NARRE_EMBEDDING_PROVIDER"] = "fake"
    database = testsupport.test_database("narrare_v2_measure_writing"); env = {"NARRE_ALLOW_FAKE": "1", "NARRE_EMBEDDING_PROVIDER": "fake"}
    try:
      with run_stack(database=database, seed_user=False, env=env):
        books, raw_stats = seed_data()
        for book in books: load_book_state(book); seed_versions(book)
        snapshot = dataset_snapshot()
        measurements: dict[str, Any] = {"variant": variant, "definitions": {"cold": "fresh browser context, first load; API/Vite started and warmed once", "warm": "same browser context and page, five repetitions after cold; cold is a fresh context first load", "network_text_fields": "body/text string fields in HTTP JSON payloads", "latency_ms": "wall clock action to rendered target; automation overhead included", "typing_with_zen": "network window spans F9 entry through save; entry_latency_ms separate", "server_side": "direct SceneVersionRepository.list_for_scene on same Postgres rows", "hygiene": {"typing_advances_updated_at_and_shelf_order": True, "same_deterministic_sequence_per_variant": True, "workspace_drained_before_capture": True, "flow_order_per_book": FLOWS, "typing_body_restored_between_reps": True}}, "environment": environment(), "data": {"demo_raw_vs_imported": raw_stats, "books": []}, "books": {}, "server_version_list": {}, "verification": {}}
        for book in books:
            novel = get_json(f"/api/writing/novels/{book['novel_id']}")
            entry = {"key": book["key"], "kind": book["kind"], "title": book["title"], "band": book["band"], "word_count": novel["word_count"], "chapter_count": novel["chapter_count"], "target_scene_id": book["target_scene_id"]}
            if book["kind"] == "demo":
                raw = raw_stats[book["key"]]
                entry |= {"raw_chapter_words": raw["chapter_words_whitespace"], "raw_chapter_chars": raw["chapter_chars"], "imported_prose_words": novel["word_count"], "imported_prose_vs_raw_words_delta": novel["word_count"] - raw["chapter_words_whitespace"]}
            else: entry["requested_words"] = book["requested_words"]
            measurements["data"]["books"].append(entry)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(); measurements["environment"]["browser"] = browser.version
            args: dict[str, Any] = {"locale": "de-DE", "viewport": {"width": 1440, "height": 900}, "color_scheme": "light"}
            warmup = browser.new_context(**args); page = warmup.new_page(); page.goto(f"{WEB_URL}/", wait_until="domcontentloaded")
            page.get_by_role("heading", name=t("writing.shelf.title")).wait_for(state="visible"); warmup.close()
            for book in books:
                measurements["books"][book["key"]] = {}
                for flow in FLOWS:
                    context = browser.new_context(**args); page = context.new_page(); metrics, observed = run_flow(page, book, flow); runs: list[dict[str, Any]] = []
                    for _ in range(5):
                        run_metrics, run_observed = run_flow(page, book, flow); runs.append({**run_metrics, "observed": run_observed})
                    context.close(); measurements["books"][book["key"]][flow] = {"cold": {**metrics, "observed": observed}, "warm": runs}
            browser.close()
        final_snapshot = dataset_snapshot()
        measurements["verification"] = {"content_sha256": digest(final_snapshot), "snapshot_unchanged_during_run": final_snapshot == snapshot, "dataset": final_snapshot}
        measurements["server_version_list"] = asyncio.run(repo_version_measures(database, {book["key"]: book["target_scene_id"] for book in books}))
    finally:
        stop_shared_web()
    target.mkdir(parents=True, exist_ok=False); path = target / "measurements.json"
    path.write_text(json.dumps(measurements, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument("--variant", required=True, help="label written under --out, e.g. before"); parser.add_argument("--out", default=".superpowers/sdd/lane7-13")
    args = parser.parse_args(argv)
    try: path = measure(args.variant, args.out)
    except DrainTimeoutError as error: print(f"measurement refused: {error}", file=sys.stderr); return 2
    data = json.loads(path.read_text(encoding="utf-8")); print(f"wrote {path} content_sha256={data['verification']['content_sha256']} script_sha256={data['environment']['script_sha256']['measure_writing.py']} test_sha256={data['environment']['script_sha256']['test_measure_writing.py']}")
    return 0
if __name__ == "__main__":
    raise SystemExit(main())

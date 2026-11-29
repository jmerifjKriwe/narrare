# First-Start Demo Package Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a real, reusable `first_start` demo that takes an isolated unconfigured Narrare instance through the `dead-signal` setup to the library.

**Architecture:** A recipe-level `setup: true` flag skips the CLI's normal seed. One new Playwright package drives the existing wizard through accessible UI locators and returns the existing `Clip` contract with no suggestions. The current camera, caption and H.264 pipeline renders the bundled recipe unchanged.

**Tech Stack:** Python 3.14, httpx, Playwright, pytest, JSON recipes, Remotion.

**Spec:** `docs/superpowers/specs/2026-11-27-first-start-demo-package-design.md`

## Global Constraints

- Keep all changes uncommitted until independent review is green.
- Use a fresh isolated database; refuse attached stacks.
- Pin fake LLM/embedding providers only at the process boundary.
- Do not mutate the canonical `dead-signal` archive.
- Use real browser, API and Postgres; no mocked product behavior in the artifact.
- Use condition-based waits; fixed waits are dwell time only.
- Return `suggestions=()` and preserve review-required suggestion semantics.
- Keep English UI and captions for the bundled recipe; no voice-over work.
- No product UI, API, schema, migration or prompt-template change.

## Review Focus

- A setup recipe must never call `_seed()` or its settings patches — pinned by Task 1's setup-mode CLI test.
- A successful wizard that leaves no readable novel must fail with a named error, not pass an empty id onward — pinned by Task 1's missing-novel test.
- An already configured or populated capture must stop before recording — pinned by Task 2's two preflight tests.
- The package must click only real, enabled setup controls and must never click the disabled workspace CTAs — pinned by Task 2's event-order test.
- The six chapters must cover a contiguous clip and the suggestions report must stay empty — pinned by Task 2's timeline assertions and Task 3's rendered report.

---

### Task 1: Setup-aware recipe capture

**Files:**
- Modify: `scripts/demo_video_manifest.py`
- Modify: `scripts/demo_video_cli.py`
- Test: `app/kernel/tests/test_demo_video_manifest.py`
- Test: `app/kernel/tests/test_demo_video_cli.py`

**Interfaces:**
- Consumes: `load_recipe(path: Path) -> Recipe`, `capture(recipe: Recipe, staging: Path) -> tuple[Clip, ...]`, `_seed(api: httpx.Client, recipe: Recipe) -> str`, `CapturePackage.__call__(page, api, novel_id, locale) -> Clip`.
- Produces: `Recipe.setup: bool = False`; setup recipes reach the first package with `novel_id=""` and later packages with the first id returned by `GET /api/writing/novels`.

- [ ] **Step 1: Write failing manifest tests**

Add a small `write_recipe(tmp_path: Path, **overrides: object) -> Path` helper to `test_demo_video_manifest.py` that writes `json.dumps(recipe_data() | overrides)` to `tmp_path / "recipe.json"`, then add:

```python
def test_recipe_defaults_to_seeded_mode(tmp_path):
    assert load_recipe(write_recipe(tmp_path)).setup is False

def test_recipe_accepts_explicit_setup_mode(tmp_path):
    assert load_recipe(write_recipe(tmp_path, setup=True)).setup is True

def test_recipe_rejects_an_unknown_setup_field(tmp_path):
    with pytest.raises(RecipeError, match="unknown recipe fields"):
        load_recipe(write_recipe(tmp_path, setup_mode=True))
```

- [ ] **Step 2: Run the manifest tests and verify the new field fails**

Run: `just test-file app/kernel/tests/test_demo_video_manifest.py`
Expected: FAIL because `Recipe.setup` does not exist and `setup` is rejected as unknown.

- [ ] **Step 3: Add the manifest field**

Add `setup: bool = False` to `Recipe`, `"setup"` to the allowed field set, and parse it with `data.get("setup", False)` after enforcing `isinstance(value, bool)`. Reject strings such as `"true"`.

- [ ] **Step 4: Run the manifest tests and verify they pass**

Run: `just test-file app/kernel/tests/test_demo_video_manifest.py`
Expected: PASS.

- [ ] **Step 5: Write failing CLI tests**

Following `test_demo_video_cli.py`'s browser/API monkeypatch pattern, add:

```python
def test_setup_capture_skips_seed_and_refreshes_the_created_novel(monkeypatch):
    # recipe.setup=True, packages=("first_start", "later")
    # fake package records novel ids; fake novels response is [{"id": "created"}]
    # assert seed calls == [], settings calls == [], package ids == ["", "created"]

def test_setup_capture_fails_when_no_novel_was_created(monkeypatch):
    # fake novels response is []
    # assert DemoVideoError names "did not create a novel"

def test_default_capture_still_seeds_once(monkeypatch):
    # recipe.setup=False, packages=("entity_interview", "later")
    # assert one seed call and package ids == ["seeded", "seeded"]
```

- [ ] **Step 6: Run the CLI tests and verify setup behavior fails**

Run: `just test-file app/kernel/tests/test_demo_video_cli.py`
Expected: FAIL on seed skipping/id refresh while the default-seed behavior remains green.

- [ ] **Step 7: Implement the setup branch in `capture()`**

Set `novel_id = "" if recipe.setup else _seed(api, recipe)`. Keep the existing package loop and context cleanup. After a package returns, when `novel_id` is still empty, GET `/api/writing/novels`, require a non-empty list and a readable first `id`, and assign it for subsequent packages. Raise `DemoVideoError("setup capture did not create a novel")` when the list is empty. Do not alter render validation or publishing.

- [ ] **Step 8: Run both task test files**

Run: `uv run pytest app/kernel/tests/test_demo_video_manifest.py app/kernel/tests/test_demo_video_cli.py -v`
Expected: PASS, including unchanged seed and atomic-publish tests.

- [ ] **Step 9: Record evidence without committing**

Record the exact test counts and confirm `git diff --check` passes. Do not stage or commit.

---

### Task 2: First-start capture package

**Files:**
- Create: `scripts/demo_video/packages/first_start.py`
- Create: `app/kernel/tests/test_demo_video_first_start.py`

**Interfaces:**
- Consumes: `Clip`, `Chapter`, `Focus`, `CaptureError`, `focus_for_locator(locator, *, scroll=True) -> Focus | None`, `CapturePackage.__call__(page: Page, api: httpx.Client, novel_id: str, locale: str) -> Clip`.
- Produces: `first_start_copy(locale: str) -> dict[str, tuple[str, str]]`, `require_fresh_instance(api: httpx.Client) -> None`, `capture(page: Page, api: httpx.Client, novel_id: str, locale: str) -> Clip`.

- [ ] **Step 1: Write failing preflight and copy tests**

Create `test_demo_video_first_start.py` with browser-free `FakeResponse`/`FakeAPI` fixtures matching the writing package's style:

```python
def test_require_fresh_instance_accepts_an_unconfigured_empty_stack():
    require_fresh_instance(api)
    assert api.calls == [("GET", "/api/setup/status"), ("GET", "/api/writing/novels")]

def test_require_fresh_instance_refuses_completed_setup():
    with pytest.raises(CaptureError, match="setup already complete"):
        require_fresh_instance(api)

def test_require_fresh_instance_refuses_an_existing_novel():
    with pytest.raises(CaptureError, match="already contains a novel"):
        require_fresh_instance(api)

def test_english_copy_defines_the_six_chapters_in_order():
    assert tuple(first_start_copy("en")) == (
        "welcome", "basis", "structure", "ai_rules", "provisioning", "library"
    )

def test_non_english_capture_is_refused_before_recording():
    with pytest.raises(CaptureError, match="English"):
        first_start_copy("fr")
```

- [ ] **Step 2: Run the package tests and verify the module is missing**

Run: `just test-file app/kernel/tests/test_demo_video_first_start.py`
Expected: FAIL on import because `scripts.demo_video.packages.first_start` does not exist.

- [ ] **Step 3: Implement preflight and copy**

`require_fresh_instance` performs the two GETs in order, requires `complete is False`, then requires an empty novels list. `first_start_copy` defines the six chapter ids and English title/caption pairs. Refuse any locale other than `en` with a named `CaptureError` before page navigation or recording.

- [ ] **Step 4: Run the preflight/copy tests and verify they pass**

Run: `just test-file app/kernel/tests/test_demo_video_first_start.py`
Expected: PASS.

- [ ] **Step 5: Write the failing capture-flow test**

Add a `FakeClock`, `FakeLocator`, `FakeExpectation` and `FakePage` following `test_demo_video_writing_continuation.py`. The fake records exact calls and supplies the post-setup response. Assert this ordered action contract:

```python
assert page.actions[:10] == [
    "goto:/",
    "heading:Step in. Your unwritten work awaits.",
    "radio:English",
    "link:»Dead Signal«",
    "url:/setup/basis?demo=dead-signal",
    "heading:How would you like to begin your literary work?",
    "value:Working title (bound):Dead Signal",
    "value:Genre (bound):Science Fiction",
    "button:Continue to step 2 — dramaturgy & structure",
    "url:/setup/structure",
    # remaining actions assert:
    # radio The Architect (Plotter)
    # radio Classic three-act arc
    # step-3 continue and URL
    # radio Silent archivist & fact-checker
    # slider Canon strictness == "3" (no End press)
    # step-4 continue and URL
    # setup POST response observed
    # heading Your atelier for “Dead Signal” is being bound.
    # text Ready (100%)
    # no click on either disabled CTA
    # link Back to the library overview
    # url:/
    # heading The Bookshelf
]
assert [chapter.id for chapter in clip.chapters] == [
    "welcome", "basis", "structure", "ai_rules", "provisioning", "library"
]
assert clip.id == "first_start"
assert clip.src == "captures/first_start.webm"
assert clip.suggestions == ()
assert clip.chapters[0].start == 0.0
assert all(left.end == right.start for left, right in zip(clip.chapters, clip.chapters[1:]))
assert clip.chapters[-1].end == pytest.approx(clip.duration)
assert "disabled-workspace" not in page.actions
```

- [ ] **Step 6: Run the capture test and verify it fails**

Run: `just test-file app/kernel/tests/test_demo_video_first_start.py`
Expected: FAIL because `capture` is not implemented.

- [ ] **Step 7: Implement `capture(page, api, novel_id, locale) -> Clip`**

Mirror the writing package's nested timing helpers and `trim_before` behavior. Call `require_fresh_instance`, then drive exactly the approved English action sequence with Playwright `expect` conditions. Focus the active heading or control for each chapter and add deliberate dwell only after readiness. Wait for the real setup POST and bound checklist before leaving provisioning. Return a six-chapter `Clip` with `suggestions=()`.

- [ ] **Step 8: Run the package tests and verify they pass**

Run: `just test-file app/kernel/tests/test_demo_video_first_start.py`
Expected: PASS, including exact action order and timeline coverage.

- [ ] **Step 9: Record evidence without committing**

Record the test count and confirm no product files changed. Do not stage or commit.

---

### Task 3: Bundle, render and prove the first-start video

**Files:**
- Create: `docs/demos/first-start.json`
- Modify: `docs/demos/README.md`
- Test: `app/kernel/tests/test_demo_video_manifest.py`
- Create: `assets/video/first-start.mp4`
- Create: `assets/video/first-start.suggestions.json`

**Interfaces:**
- Consumes: `Recipe.setup`, `load_recipe(path: Path) -> Recipe`, `first_start.capture`, existing capture/render CLI.
- Produces: a bundled English setup recipe, rendered MP4 and an empty suggestions report.

- [ ] **Step 1: Write the failing bundled-recipe test**

```python
def test_first_start_recipe_loads_in_setup_mode():
    recipe = load_recipe(Path("docs/demos/first-start.json"))
    assert recipe.id == "first-start"
    assert recipe.demo == "dead-signal"
    assert recipe.locale == "en"
    assert recipe.packages == ("first_start",)
    assert recipe.setup is True
    assert recipe.output == Path("assets/video/first-start.mp4")
```

- [ ] **Step 2: Run the manifest test and verify the recipe is missing**

Run: `just test-file app/kernel/tests/test_demo_video_manifest.py`
Expected: FAIL because `docs/demos/first-start.json` does not exist.

- [ ] **Step 3: Add the bundled recipe and usage documentation**

Create the recipe with:

The field set below is historical: Task 11 removed `subtitle` and `outro.body`; the
current shape is in `docs/demos/README.md`.

```json
{
  "id": "first-start",
  "title": "From first open to ready",
  "subtitle": "Set up Dead Signal in Narrare and arrive at a library ready for writing.",
  "demo": "dead-signal",
  "locale": "en",
  "packages": ["first_start"],
  "setup": true,
  "output": "assets/video/first-start.mp4",
  "outro": {
    "title": "Your atelier is ready.",
    "body": "Dead Signal is set up, and you keep the final say."
  }
}
```

Document `first_start`, the `setup: true` contract, and the honest absence of a provider/API-key step in `docs/demos/README.md`.

- [ ] **Step 4: Verify recipe parsing and all unit tests for this feature**

Run: `uv run pytest app/kernel/tests/test_demo_video_manifest.py app/kernel/tests/test_demo_video_cli.py app/kernel/tests/test_demo_video_first_start.py -v`
Expected: PASS.

- [ ] **Step 5: Capture and render the real artifact**

Run: `just demo-video --recipe docs/demos/first-start.json`
Expected: a new `assets/video/first-start.mp4` and `assets/video/first-start.suggestions.json` containing `[]`; the previous artifacts remain untouched on failure.

- [ ] **Step 6: Inspect frames and metadata**

Save representative frames under `/tmp/opencode/first-start/` for welcome, bound basis, each selection, provisioning, the disabled CTAs beside the real return link, and the final library. Read those images. Use the CLI's validated render metadata to confirm 1920x1080, 30 fps, six contiguous chapters and a coherent duration. Confirm no `.demo-video-*` staging directory remains.

- [ ] **Step 7: Run the feature's E2E and project gates**

Run:

```bash
just test-e2e-file app/capabilities/setup/e2e/test_setup_e2e.py
just check
just video-check
just test
just test-frontend
just build
```

Expected: all green. Read the final counts; do not treat a started command as evidence.

- [ ] **Step 8: Independent review and final diff check**

Dispatch a read-only reviewer over the complete uncommitted diff and both rendered artifacts. Fix every Critical/Important finding and rerun the affected gates. Then run `git diff --check`, confirm only intended files changed and leave everything uncommitted for the integration decision.

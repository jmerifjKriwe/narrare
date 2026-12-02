# Generator Nav Requires Path Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make capability generation refuse `nav: true` when `path` is absent, instead of emitting a contradictory docs row.

**Architecture:** Add one shape guard in `scripts/generate_capabilities.py:facts()` alongside its existing field validations, and replace the test that currently pins the contradictory behavior with a refusal test. No generated view changes, no schema changes, no real capability is affected.

**Tech Stack:** Python 3.14, pytest, existing generator test helpers (`_facts_tree`, `locales`, `catalogs`, `facts`) in `app/api/test_capability_views.py`.

**Spec:** GitHub issue #969 “The generator accepts nav true without a path” (`https://github.com/jmerifjKriwe/narrare/issues/969`). Owner gave the CONSTRAINTS.md “Changing a rule” NEEDS-APPROVAL nod in session on 2026-12-02.

## Global Constraints

- **NEEDS-APPROVAL satisfied:** adding this generator check was explicitly approved by the owner in session (2026-12-02), addressing `docs/_shared/CONSTRAINTS.md` “Changing a rule”.
- **Facts only / generated views:** `capability.yaml` shape is validated in `facts()`; generated views are never hand-edited.
- **No silent contradiction:** a nav entry without a path must stop generation with a named source file, not render `— | ✓` in docs or drop silently from nav.
- **Test style:** follow existing `app/api/test_capability_views.py` patterns — miniature repo via `_facts_tree`, `pytest.raises(SystemExit, match=...)`.
- **Commit:** Conventional Commit; tooling-scope work uses a hidden type (`chore(tooling)`) per AGENTS.md, not `fix(tooling)`; no `User-visible:` trailer for this internal generator guard; agent commits end with `Assisted-by: OpenCode (<model>)` via `git commit --trailer`.

## Review Focus

- **Empty path normalized to absent:** `facts()` already does `raw.get("path") or None`, so `path: ""` with `nav: true` hits the same guard as an absent path; the refusal test should cover the absent-path case the issue pinned, and the guard must operate on normalized `entry.path`.
- **Web-less capabilities:** the guard applies regardless of `web/` ownership; a nav flag without a path is invalid shape, not a UI-row concern.
- **No real capability regression:** all 7 current `app/capabilities/*/capability.yaml` files have no `nav: true` without `path`; `just generate` / committed-view drift tests must stay green.

---

### Task 1: Refuse nav without path

**Files:**
- Modify: `scripts/generate_capabilities.py:341-343` (add guard in `facts()`)
- Modify: `app/api/test_capability_views.py:273-292` (replace pinned acceptance test with refusal test)
- Test: `app/api/test_capability_views.py`

**Interfaces:**
- Consumes: `Facts.nav: bool`, `Facts.path: str | None` already normalized by `facts()`; existing miniature-repo helper `_facts_tree(tmp_path, *, title, owns_web, fields, catalog_keys)`.
- Produces: `facts()` raises `SystemExit` with message containing `nav is true but path is absent` and naming `{source}` when `entry.nav` is true and `entry.path is None`.

- [ ] **Step 1: Write the failing refusal test**

Replace `test_an_absent_path_never_reaches_a_view_as_none` (lines 273-292) with:

```python
def test_nav_without_a_path_stops_generation(tmp_path: Path) -> None:
    # A nav entry is a link: nav true without a path is a contradiction, so
    # generation stops naming the file instead of rendering a docs row with
    # no route and silently omitting the nav entry.
    root = _facts_tree(
        tmp_path,
        title="demo.heading",
        owns_web=True,
        fields="needs: []\nnav: true",
        catalog_keys=("demo.heading",),
    )
    known = locales(root)
    loaded = catalogs(root, known)
    with pytest.raises(SystemExit, match=r"nav is true but path is absent"):
        facts(root, known, loaded)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `just test-file app/api/test_capability_views.py -k nav_without_a_path_stops_generation -v`
Expected: FAIL because `facts()` currently accepts `nav: true` with absent path and returns entries (no `SystemExit`).

- [ ] **Step 3: Add the guard in `facts()`**

In `scripts/generate_capabilities.py`, inside `facts()`, after the `unknown_needs` check (after line 343) and before the `if entry.id in present:` web-title block, add:

```python
        if entry.nav and entry.path is None:
            raise SystemExit(f"{source}: nav is true but path is absent; a nav entry needs a path")
```

- [ ] **Step 4: Run the targeted test to verify it passes**

Run: `just test-file app/api/test_capability_views.py -k nav_without_a_path_stops_generation -v`
Expected: PASS.

- [ ] **Step 5: Run the full capability-views test file**

Run: `just test-file app/api/test_capability_views.py -v`
Expected: PASS; no other test constructs `nav: true` without `path`.

- [ ] **Step 6: Verify generated views are unchanged**

Run: `just generate`
Then: `git diff --exit-code -- app/generated web/lib/generated docs/user`
Expected: no diff, because no real `capability.yaml` has `nav: true` without `path`.

- [ ] **Step 7: Commit**

```bash
git add scripts/generate_capabilities.py app/api/test_capability_views.py docs/superpowers/plans/2026-12-02-generator-nav-requires-path.md
git commit -m "$(cat <<'EOF'
chore(tooling): reject nav without path in capability facts

A capability.yaml with nav true but no path produced a contradictory
state: docs_index rendered a nav checkmark with no route while
typescript_nav silently omitted the entry. facts() now refuses that
shape, naming the source file.

Closes #969
EOF
)" --trailer "Assisted-by: OpenCode (iceman-contributor-free)"
```

Expected: commit created; pre-commit hooks pass. If hooks reformat, re-add and retry once.
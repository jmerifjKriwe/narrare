# AI-eval review dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a loopback-only maintainer dashboard that reviews AI-eval submissions (including open GitHub PRs), auto-prefills PR numbers, and writes validated promotions or removals to `curated.json` and `RESULTS.md`.

**Architecture:** Four small modules under `scripts/ai_eval/`: a read-only GitHub REST client over `httpx`, a review service that reuses `validate.py`/`report.py` rules and owns the manifest/report writes, a server-rendered HTML page module with no JavaScript, and a standard-library loopback HTTP server wired as the `dashboard` subcommand. Existing validation and manifest code gains thin public seams instead of duplicating rules.

**Tech Stack:** Python 3.14, `httpx` (already a dependency), standard-library `http.server` / `urllib`, pytest. No new dependency, no JavaScript, no build step.

**Spec:** `docs/superpowers/specs/2026-12-29-ai-eval-review-dashboard-design.md` (currently `~/.opencode/plan/2026-12-29-ai-eval-review-dashboard-design.md`; the build session moves it there).

## Global Constraints

- `scripts/ai_eval` imports nothing from `app/` and uses the standard library plus `httpx` only.
- GitHub access is GET-only; local records, tokens and environment values are never sent to GitHub; error text never contains a token, URL, or credential.
- Server binds `127.0.0.1` only; page has no JavaScript and no external assets; every dynamic value is escaped with `html.escape(quote=True)`.
- Manifest rules stay in `report.py`: entry keys exactly `record`, `level`, `by`, `on`, `basis`; `basis` keys exactly `record`, `pull_request`, `record_pull_request`; `level` in `reproduced`/`curated`; `by` passes `publish_label` and no secret pattern; `on` is `YYYY-MM-DD`; `reproduced` requires same `public_key` and distinct PR numbers; neither record may be a proof form; `record != basis.record`; refs match `(published|submissions)/<name>.json`.
- Open PR submissions are preview-only until the record exists locally; proof records are never promotable.
- A validation failure leaves `curated.json` and `RESULTS.md` byte-identical; `curated.json` is refused when it is a symlink.
- Developer tooling: unit/integration tests only, no E2E; no new mandatory gate, rule, required document or Justfile recipe (`just ai-eval` already forwards arguments).
- After each task's review is green, commit with a hidden type, e.g. `chore(ai-eval): ...`, plus `git commit --trailer "Assisted-by: OpenCode (<model>)"`.

## Review Focus

- Untrusted text in PR titles, filenames, record fields and form values — including `<script>`, path traversal in `record`/`basis_record`, or an oversized body — must be escaped or rejected, never written outside the report root.
- GitHub unavailability, rate limiting, malformed JSON, pagination, and fork PRs without a head repository must degrade to a banner while locals and manual promotion keep working.
- Partial, concurrent, read-only, or symlinked manifest/report writes must not corrupt the valid files, and atomic replacement must not leave a temp file behind.
- Misattributed PR numbers: auto-detected values are only editable proposals, and `reproduced` rules (same key, different PRs, non-proof) are enforced on what is actually written.
- Invalid, oversized, non-UTF-8 or wrong-channel projection bytes from a local file or an open PR must appear as validation problem codes, never crash the page.

---

### Task 1: Offline validation and manifest seams

**Files:**
- Modify: `scripts/ai_eval/validate.py` (`read_checked`, `validate_file` at lines 572-585)
- Modify: `scripts/ai_eval/report.py` (lines 183-340: curated dataclasses, record reader, decision parser/checker, `load_curated`)
- Test: `scripts/tests/test_ai_eval_validate.py`, `scripts/tests/test_ai_eval_report.py`

**Interfaces:**
- Consumes: existing `Validation`, `validate`, `read_checked`, `CuratedEntry`, `CuratedBasis`, `FIXTURES`, `MAX_EXPORT_BYTES`.
- Produces:
  - `validate.check_bytes(raw: bytes, *, datasets_root: Path, channel: str = "local") -> tuple[Validation, object | None]`
  - `report.Record` (public rename of `_Record`, same fields/properties `path`, `channel`, `key`, `created`, `data`, `reference`, `is_proof`)
  - `report.read_record(path: Path, channel: str, datasets_root: Path) -> tuple[Record | None, tuple[str, ...]]` (public rename of `_read_record`, same behavior)
  - `report.parse_curated(raw: object) -> CuratedEntry` (public rename of `_decision`, same behavior)
  - `report.record_ref(value: object) -> str` (public rename of `_record_ref`, same behavior)
  - `report.check_curated(entries: Sequence[CuratedEntry], root: Path, *, datasets_root: Path = FIXTURES) -> None` (raises `ValueError("invalid_curated")` on duplicate record refs, symlinked channel directory, missing/invalid referenced record, or invalid decision)
  - `report.dump_curated(entries: Sequence[CuratedEntry]) -> str` (JSON list, `indent=2, sort_keys=True`, trailing newline, `on` as ISO date)
  - `report.write_curated(entries: Sequence[CuratedEntry], path: Path) -> None` (atomic replace through `write_report(dump_curated(entries), path)`); `write_report` removes its temporary file when the final replace raises

- [ ] **Step 1: Write failing `check_bytes` tests**

Add to `scripts/tests/test_ai_eval_validate.py` (reusing the existing `record`, `_quality`, `_project` helpers; import `check_bytes`, `MAX_EXPORT_BYTES`):

```python
def test_check_bytes_matches_read_checked_and_enforces_public_cap(record, tree):
    _quality(record)
    projection = _project(record, tree)
    validation, parsed = check_bytes(
        json.dumps(projection).encode(), datasets_root=tree, channel="submissions"
    )
    assert validation.verdict == "consistent"
    assert parsed == projection
    oversized, raw = check_bytes(
        b" " * (MAX_EXPORT_BYTES + 1), datasets_root=tree, channel="submissions"
    )
    assert (oversized.verdict, oversized.problems, raw) == (
        "inconsistent", ("too_large:$",), None
    )
    duplicate, raw = check_bytes(
        b'{"a":1,"a":2}', datasets_root=tree, channel="submissions"
    )
    assert (duplicate.problems, raw) == (("invalid_json:$",), None)
```

Also assert `check_bytes` on a local record's bytes with `channel="submissions"` yields `wrong_channel:$`.

- [ ] **Step 2: Run the test to verify it fails**

Run: `just test-file scripts/tests/test_ai_eval_validate.py -k check_bytes`
Expected: FAIL / collection error because `check_bytes` does not exist.

- [ ] **Step 3: Implement `check_bytes` and route `read_checked` through it**

In `scripts/ai_eval/validate.py`, add `check_bytes` carrying the size cap (`channel != "local"` and `len(raw) > MAX_EXPORT_BYTES` → `too_large:$`, `None`), UTF-8 JSON parsing with `object_pairs_hook=_unique_object`, the existing `ValueError, RecursionError` catch → `invalid_json:$`, and `validate(...)`. `read_checked` keeps its `OSError` → `invalid_json:$` guard and delegates to `check_bytes`.

- [ ] **Step 4: Run the validate tests**

Run: `just test-file scripts/tests/test_ai_eval_validate.py`
Expected: all pass.

- [ ] **Step 5: Write failing tests for the public report seams**

Add to `scripts/tests/test_ai_eval_report.py` (using the existing `Records` fixture):

```python
MANIFEST = {
    "record": "submissions/subject.public.json",
    "level": "reproduced",
    "by": "Maintainer",
    "on": "2026-12-29",
    "basis": {
        "record": "published/basis.public.json",
        "pull_request": 101,
        "record_pull_request": 102,
    },
}


def test_check_curated_accepts_valid_and_rejects_duplicates_and_missing(records):
    subject = records.record()
    records.publish(subject, "subject", channel="submissions")
    records.publish(subject, "basis", channel="published")
    entry = parse_curated(MANIFEST)
    check_curated([entry], records.reports)
    with pytest.raises(ValueError, match="invalid_curated"):
        check_curated([entry, entry], records.reports)
    missing = parse_curated({**MANIFEST, "record": "submissions/missing.public.json"})
    with pytest.raises(ValueError, match="invalid_curated"):
        check_curated([missing], records.reports)


def test_dump_curated_and_write_curated_round_trip(records, tmp_path):
    subject = records.record()
    records.publish(subject, "subject", channel="submissions")
    records.publish(subject, "basis", channel="published")
    entry = parse_curated(MANIFEST)
    path = tmp_path / "curated.json"
    write_curated([entry], path)
    assert json.loads(path.read_text()) == [MANIFEST]
    assert path.read_text().endswith("\n")
    assert load_curated(path, datasets_root=records.root) == [entry]
```

- [ ] **Step 6: Run to verify failure, then implement the report seams**

Run: `just test-file scripts/tests/test_ai_eval_report.py -k "check_curated or dump_curated"`
Expected: FAIL before implementation.

In `scripts/ai_eval/report.py`: rename `_Record` → `Record`, `_read_record` → `read_record`, `_decision` → `parse_curated`, `_record_ref` → `record_ref` and update all internal references. Extract the body of `load_curated` after parsing into `check_curated(entries, root, *, datasets_root=FIXTURES)` (duplicate ref check, channel symlink check, referenced record read, `_check_decision`); `load_curated` parses the bytes and calls `check_curated(entries, path.parent, datasets_root=datasets_root)`. Add `dump_curated` and `write_curated` as specified. Harden `write_report`: wrap `Path(stream.name).replace(path)` in `try/except OSError`, unlink `stream.name` with `missing_ok=True`, and re-raise. Add a test that calls `write_report` with a directory as target and asserts the parent contains no leftover temp file.

- [ ] **Step 7: Run both suites**

Run: `just test-file scripts/tests/test_ai_eval_report.py` and `just test-file scripts/tests/test_ai_eval_validate.py`
Expected: all pass, existing tests unchanged.

- [ ] **Step 8: Commit after the review is green**

`chore(ai-eval): expose offline validation and manifest seams` with the `Assisted-by:` trailer.

---

### Task 2: Read-only GitHub REST client

**Files:**
- Create: `scripts/ai_eval/github.py`
- Create: `scripts/tests/test_ai_eval_github.py`

**Interfaces:**
- Consumes: `httpx`, `MAX_EXPORT_BYTES` from `scripts/ai_eval/validate.py`.
- Produces:
  - `API_ROOT = "https://api.github.com"`, `TIMEOUT_S = 10.0`, `MAX_OPEN_PAGES = 5`, `MAX_FILE_PAGES = 5`
  - `class GitHubError(Exception)`
  - `@dataclass(frozen=True) class OpenPullRequest: number: int; title: str; author: str; head_repository: str; head_sha: str; submissions: tuple[str, ...]` (`submissions` entries are `"submissions/<name>.json"`)
  - `class GitHubSource(Protocol)` with `clear_cache() -> None`, `open_submission_pull_requests(report_prefix: str) -> list[OpenPullRequest]`, `file_at(repository: str, path: str, ref: str) -> bytes`, `pull_request_for_path(path: str) -> int | None`, `close() -> None`
  - `class GitHubClient(GitHubSource)`: `__init__(repository: str, *, token: str | None = None, transport: httpx.BaseTransport | None = None, timeout_s: float = TIMEOUT_S)`; raises `ValueError("invalid_repository")` unless `repository` matches `^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$`
  - `github_token(environ: Mapping[str, str] | None = None) -> str | None` (`GH_TOKEN` first, then `GITHUB_TOKEN`; empty string → `None`)
  - `parse_github_remote(url: str) -> str | None` (HTTPS/HTTP `github.com/owner/repo(.git)`, `ssh://git@github.com/owner/repo(.git)`, `git@github.com:owner/repo(.git)`; returns `owner/repo`; other hosts/hosts with extra path → `None`)
  - `remote_repository(remotes: Mapping[str, str]) -> str | None` (parse each URL; prefer remote named `narrare`, else alphabetically first GitHub remote)
  - `git_remotes() -> dict[str, str]` (parses `git remote -v` fetch URLs; `{}` on subprocess failure)
  - `detect_repository() -> str | None` (`remote_repository(git_remotes())`)

**Behaviour pinned:**
- `httpx.Client(base_url=API_ROOT, timeout=timeout_s, follow_redirects=False, trust_env=False, transport=transport, headers={...})`; headers `Accept: application/vnd.github+json`, `X-GitHub-Api-Version: 2022-11-28`, `User-Agent: narrare-ai-eval-dashboard`, and `Authorization: Bearer <token>` only when a token exists.
- HTTP errors: `httpx.HTTPError` → `GitHubError("github unreachable")`; non-2xx → `GitHubError(f"github status {status}")`; invalid JSON → `GitHubError("github invalid response")`. Messages never include URL, path or token.
- `open_submission_pull_requests`: GET `/repos/{repo}/pulls` with `state=open`, `per_page=100`, pages 1..`MAX_OPEN_PAGES`, following further pages only while 100 items came back or `Link` has `rel="next"`. For each PR GET `/repos/{repo}/pulls/{number}/files` (pages 1..`MAX_FILE_PAGES`). Keep paths matching `^{report_prefix}/submissions/[^/]+\.json$` with `status != "removed"`; references are the suffix starting at `submissions/`. `author` is `user.login` or `"ghost"`; skip PRs with no head repository. Results cached per prefix; `clear_cache()` drops PR, file-content and path-lookup caches.
- `file_at(repository, path, ref)`: stream GET `/repos/{repository}/contents/{quote(path, safe="/")}` with `params={"ref": ref}` and `Accept: application/vnd.github.raw+json`; read at most `MAX_EXPORT_BYTES + 1` bytes and return them; non-200 raises GitHubError. The repository argument is used verbatim so fork heads work.
- `pull_request_for_path(path)`: GET `/repos/{repo}/commits` with `path=path`, `per_page=5`; for each commit SHA GET `/repos/{repo}/commits/{sha}/pulls`; return the first PR `number` found, else `None`; 404 from the commits call → `None`; cache result per path.
- `close()` closes the underlying `httpx.Client`.

- [ ] **Step 1: Write failing tests**

Create `scripts/tests/test_ai_eval_github.py` with `httpx.MockTransport` handlers. Cover at least:

```python
@pytest.mark.parametrize(("url", "expected"), [
    ("https://github.com/acme/narrare.git", "acme/narrare"),
    ("git@github.com:acme/narrare.git", "acme/narrare"),
    ("ssh://git@github.com/acme/narrare", "acme/narrare"),
    ("https://gitlab.com/acme/narrare.git", None),
    ("https://github.com/acme/narrare/tree/main", None),
])
def test_parse_github_remote(url, expected):
    assert parse_github_remote(url) == expected


def test_remote_repository_prefers_narrare_and_avoids_origin_assumption():
    remotes = {"upstream": "git@github.com:other/repo.git", "narrare": "https://github.com/acme/narrare.git"}
    assert remote_repository(remotes) == "acme/narrare"
    assert remote_repository({"zeta": "https://github.com/z/z.git", "alpha": "https://github.com/a/a.git"}) == "a/a"


def test_open_submission_pull_requests_filters_and_paginates():
    seen = []
    def handler(request):
        seen.append(str(request.url))
        if request.url.path.endswith("/files"):
            return httpx.Response(200, json=[
                {"filename": f"{PREFIX}/submissions/ok.public.json", "status": "added"},
                {"filename": f"{PREFIX}/submissions/removed.public.json", "status": "removed"},
                {"filename": f"{PREFIX}/submissions/nested/x.public.json", "status": "added"},
                {"filename": "other/file.json", "status": "added"},
            ])
        return httpx.Response(200, json=[{"number": 7, "title": "T", "user": {"login": "m"},
            "head": {"sha": "abc", "repo": {"full_name": "acme/narrare"}}}])
    client = GitHubClient("acme/narrare", token="secret-token", transport=httpx.MockTransport(handler))
    prs = client.open_submission_pull_requests(PREFIX)
    assert [(p.number, p.author, p.head_repository, p.head_sha, p.submissions) for p in prs] == [
        (7, "m", "acme/narrare", "abc", ("submissions/ok.public.json",))
    ]
```

Also test: two open PR pages produce both PRs; `file_at` returns at most `MAX_EXPORT_BYTES + 1` bytes from a larger raw body and uses the passed repository/path/ref; `file_at` 404 raises `GitHubError` without token/path in the message; transport `httpx.ConnectError` → `GitHubError("github unreachable")`; `pull_request_for_path` follows commits → pulls, caches (second call makes no new requests), returns `None` when no associated PR; `github_token` precedence; `GitHubClient("bad name")` raises `invalid_repository`.

- [ ] **Step 2: Run tests to verify failure**

Run: `just test-file scripts/tests/test_ai_eval_github.py`
Expected: FAIL (module missing).

- [ ] **Step 3: Implement `github.py`**

Implement constants, error/type/Protocol, URL/remote/token helpers, and `GitHubClient` as pinned. Keep helper `_get_json` and `_raise_for_status(response)` private; use `urllib.parse.quote`.

- [ ] **Step 4: Run the suite**

Run: `just test-file scripts/tests/test_ai_eval_github.py`
Expected: all pass.

- [ ] **Step 5: Commit after the review is green**

`chore(ai-eval): add read-only GitHub client for eval submissions` with the `Assisted-by:` trailer.

---

### Task 3: Review service and manifest writes

**Files:**
- Create: `scripts/ai_eval/review.py`
- Create: `scripts/tests/test_ai_eval_review.py`

**Interfaces:**
- Consumes: `validate.check_bytes`, `report.Record`, `report.read_record`, `report.parse_curated`, `report.record_ref`, `report.check_curated`, `report.dump_curated`, `report.write_curated`, `report.load_curated`, `report.build_report`, `report.write_report`, `report.REPORTS`, `report.FIXTURES`, `report.CuratedEntry`, `report.CuratedBasis`, `contract.RunRecord`, `github.GitHubSource`, `github.OpenPullRequest`, `github.GitHubError`.
- Produces:
  - `REPORT_PREFIX = "docs/superpowers/reports/ai-eval"`
  - `class ReviewError(Exception)` with `problems: tuple[str, ...]` and `__init__(self, problems: Sequence[str])`
  - `@dataclass(frozen=True) class RecordSummary`: `reference: str`, `channel: str`, `key: str`, `created: str`, `task: str`, `dataset_id: str`, `split: str`, `form: str`, `model: str`, `is_proof: bool`, `metrics: tuple[tuple[str, float | None, int], ...]`, `counts: tuple[tuple[str, int], ...]`, `input_tokens: int | None`, `output_tokens: int | None`, `cost_known_sum: float`, `cost_complete: bool`
  - `@dataclass(frozen=True) class LocalRecord`: `reference: str`, `channel: str`, `problems: tuple[str, ...]`, `summary: RecordSummary | None`, `promoted: CuratedEntry | None`, `detected_pr: int | None`
  - `@dataclass(frozen=True) class OpenSubmission`: `pull_request: int`, `title: str`, `author: str`, `reference: str`, `validation: Validation`, `summary: RecordSummary | None`
  - `@dataclass(frozen=True) class DashboardState`: `root: Path`, `github_status: str` (`"ok" | "offline" | "unavailable" | "no_repository"`), `github_message: str | None`, `scan_problem: str | None`, `local_records: tuple[LocalRecord, ...]`, `open_submissions: tuple[OpenSubmission, ...]`, `curated: tuple[CuratedEntry, ...]`, `manifest_problem: str | None`
  - `@dataclass(frozen=True) class RecordDetail`: `reference: str`, `record: LocalRecord | None`, `preview: OpenSubmission | None`, `candidates: tuple[LocalRecord, ...]`
  - `summarize(reference: str, channel: str, data: c.RunRecord) -> RecordSummary`
  - `build_state(root: Path, *, client: GitHubSource | None = None, offline: bool = False, datasets_root: Path = FIXTURES) -> DashboardState`
  - `detail_for(state: DashboardState, reference: str) -> RecordDetail | None`
  - `initial_form(detail: RecordDetail, *, basis: str | None = None) -> dict[str, str]` (keys `record`, `level`, `by`, `on`, `basis_record`, `basis_pull_request`, `record_pull_request`; all string values)
  - `promote(root: Path, *, record: str, level: str, by: str, on: str, basis_record: str, basis_pull_request: int, record_pull_request: int, datasets_root: Path = FIXTURES) -> list[CuratedEntry]`
  - `remove(root: Path, *, record: str, datasets_root: Path = FIXTURES) -> list[CuratedEntry]`

**Problem codes (`ReviewError.problems`):** `invalid_curated`, `unsafe_manifest`, `invalid_manifest`, `record_not_local`, `invalid_record`, `proof_record`, `basis_missing`, `basis_invalid`, `basis_proof`, `reproduced_key_mismatch`, `reproduced_same_pull_request`, `not_promoted`, `invalid_report`, `write_failed`.

**Data mapping pinned:**
- `summarize`: `key` from `public_key` for public channels else `compatibility_key`; `dataset_id` from `data["dataset"]["id"]`, `split` from `data["dataset"]["split"]`; `form` from `data["execution"]["form"]`; `model` from `data["model"]["id"]`; `is_proof` from `form in c.PROOF_FORMS`; `metrics` = sorted `(metric, mean, n_defined)` over `data["totals"]["metrics"]`; `counts` in this order `(("total", n_total), ("ok", n_ok), ("error", n_error), ("abstain", n_abstain), ("unchanged", n_unchanged), ("task_success", n_task_success))`; tokens/cost from `totals`.
- `build_state`:
  - Manifest: if `root/"curated.json"` is a symlink or `load_curated` raises → `manifest_problem="invalid_curated"`, `curated=()`. Missing file → `curated=()`, no problem.
  - Scan channels `("published", "submissions")`: missing directory skipped; symlink/non-directory sets `scan_problem="unsafe_report_directory"` and continues; sorted `*.json` files go through `read_record`, valid → `summary` via `summarize`, invalid → `problems` codes with `summary=None`; attach `promoted` from the loaded manifest map; `detected_pr=None` initially.
  - GitHub: offline → status `"offline"`; `client is None` → `"no_repository"` with message `"no GitHub repository configured"`; otherwise fetch open submissions and validate each with `check_bytes(..., channel="submissions")` (consistent → `summary=summarize(ref, "submissions", parsed)`). If that fetch raises `GitHubError`, set status `"unavailable"` with message `str(exc)` and skip all path lookups. Otherwise, for each valid local record call `pull_request_for_path(f"{REPORT_PREFIX}/{ref}")` storing `detected_pr`; a lookup `GitHubError` sets unavailable and stops further lookups. Status `"ok"` when no error.
  - Ordering: `local_records` sorted by `(channel, reference)` (published before submissions), `open_submissions` by `(pull_request, reference)`.
- `detail_for`: local record wins over a preview with the same reference; `preview` is set only when no local record matches; `candidates` for a valid non-proof local record are all other valid non-proof local records sorted by `(summary.key != subject.summary.key, reference)`; otherwise empty. Unknown reference → `None`.
- `initial_form`: existing promotion wins for `level`, `by`, `on`, `basis_record`, `basis_pull_request` (from `basis.pull_request`), `record_pull_request` (from `basis.record_pull_request`). Otherwise `level="curated"`, `by=""`, `on=date.today().isoformat()`, empty basis fields, `record_pull_request` = detected PR as string when present. When `basis` matches a candidate reference, set `basis_record` to it and `basis_pull_request` to that candidate's detected PR string when present (else `""`).
- `promote` order: `parse_curated` on the built raw manifest dict (ValueError → `invalid_curated`); symlink manifest → `unsafe_manifest`; invalid existing manifest → `invalid_manifest`; missing subject file → `record_not_local`; subject `read_record` None → `invalid_record`; subject proof → `proof_record`; missing basis file → `basis_missing`; basis invalid → `basis_invalid`; basis proof → `basis_proof`; same record/basis → `invalid_curated`; `reproduced` with different keys → `reproduced_key_mismatch`; `reproduced` with equal PR numbers → `reproduced_same_pull_request`; replace existing entry for the same `record` in place or append; `check_curated` (ValueError → `invalid_curated`); render `build_report` before any write (ValueError → `invalid_report`); before writing either file, require `RESULTS.md` to be absent or a regular file (symlink or directory → `write_failed`); then `write_curated` and `write_report` (OSError → `write_failed`); return the new entries.
- `remove`: `record_ref` validate (ValueError → `invalid_curated`); symlink → `unsafe_manifest`; invalid manifest → `invalid_manifest`; absent entry → `not_promoted`; drop matching entry; `check_curated`, `build_report`, same `RESULTS.md` preflight, write manifest then report with the same error mapping.

- [ ] **Step 1: Write failing tests**

Create `scripts/tests/test_ai_eval_review.py` reusing `tree` from `scripts.tests.test_ai_eval_runner`, `_quality`/`_project` from `scripts.tests.test_ai_eval_validate`, and `Records` from `scripts.tests.test_ai_eval_report`. Add a small `FakeGitHub` implementing `GitHubSource`: `FakeGitHub(open_prs=(), files=None, path_prs=None, error=None)`; `open_submission_pull_requests` returns `list(open_prs)` or raises `error`, `file_at` returns `files[(repository, path, ref)]` or raises `GitHubError("github status 404")`, `pull_request_for_path` returns `path_prs.get(path)`, `clear_cache` records a call, `close` is a no-op. Cover at least:

```python
def test_build_state_reports_valid_invalid_and_promoted(records):
    subject = records.record()
    subject_path = records.publish(subject, "subject", channel="published")
    basis_path = records.publish(subject, "basis", channel="published")
    records.curate(subject_path, basis_path)
    (records.reports / "published" / "broken.json").write_text("{")
    state = build_state(records.reports, offline=True, datasets_root=records.root)
    by_ref = {r.reference: r for r in state.local_records}
    assert by_ref["published/subject.public.json"].summary is not None
    assert by_ref["published/broken.json"].summary is None
    assert by_ref["published/broken.json"].problems
    assert by_ref["published/subject.public.json"].promoted is not None


def test_open_pr_submissions_are_preview_only(records):
    subject = records.record()
    basis = records.publish(subject, "basis", channel="published")
    fake = FakeGitHub(
        open_prs=[
            OpenPullRequest(
                7, "T", "m", "acme/narrare", "abc", ("submissions/new.public.json",)
            )
        ],
        files={
            (
                "acme/narrare",
                f"{REPORT_PREFIX}/submissions/new.public.json",
                "abc",
            ): basis.read_bytes()
        },
    )
    state = build_state(records.reports, client=fake, datasets_root=records.root)
    sub = state.open_submissions[0]
    assert sub.validation.verdict == "consistent" and sub.summary is not None
    detail = detail_for(state, sub.reference)
    assert detail.preview is not None and detail.record is None
    with pytest.raises(ReviewError) as caught:
        promote(
            records.reports,
            record=sub.reference,
            level="curated",
            by="Maintainer",
            on="2026-12-29",
            basis_record="published/basis.public.json",
            basis_pull_request=101,
            record_pull_request=7,
            datasets_root=records.root,
        )
    assert caught.value.problems == ("record_not_local",)
```

Further tests: `promote` success writes manifest JSON matching `dump_curated` and `RESULTS.md` containing the decision label; re-promoting same record replaces in place (length stays, updated `by`/date); removal deletes and rewrites; parameterized rejections produce the exact problem codes and leave `curated.json`/`RESULTS.md` bytes unchanged: `invalid_curated` (bad `by`, bad date, non-positive PR, same record/basis, path traversal `record="../x"`), `record_not_local`, `invalid_record`, `proof_record`, `basis_missing`, `basis_invalid`, `basis_proof`, `reproduced_key_mismatch`, `reproduced_same_pull_request`, `unsafe_manifest` (symlink manifest), `invalid_manifest` (garbage manifest), `write_failed` (`RESULTS.md` is a directory, manifest unchanged), `not_promoted`. Test GitHub failure → `github_status == "unavailable"` with sanitized message and locals still present; `detail_for` basis ordering puts same-key candidates first; `initial_form` prefills detected PRs, existing promotion, and `basis=` link.

- [ ] **Step 2: Run tests to verify failure**

Run: `just test-file scripts/tests/test_ai_eval_review.py`
Expected: FAIL (module missing).

- [ ] **Step 3: Implement `review.py`**

Implement dataclasses, `summarize`, `build_state`, `detail_for`, `initial_form`, `promote`, `remove`. Use `report`/`validate` seams only; do not import private names from `report`.

- [ ] **Step 4: Run the suite**

Run: `just test-file scripts/tests/test_ai_eval_review.py`
Expected: all pass.

- [ ] **Step 5: Commit after the review is green**

`chore(ai-eval): add review state and curated manifest service` with the `Assisted-by:` trailer.

---

### Task 4: Server-rendered review page

**Files:**
- Create: `scripts/ai_eval/dashboard_page.py`
- Create: `scripts/tests/test_ai_eval_dashboard.py`

**Interfaces:**
- Consumes: `review.DashboardState`, `review.RecordDetail`, `review.RecordSummary`, `review.LocalRecord`, `review.OpenSubmission`, `report._decision_label` is private — render promotion text from `CuratedEntry` fields locally (no private import).
- Produces:
  - `render_index(state: DashboardState) -> str`
  - `render_detail(state: DashboardState, detail: RecordDetail | None, *, token: str, form: Mapping[str, str], errors: Sequence[str] = (), notice: str | None = None) -> str`

**Page contract pinned:**
- Both return complete HTML documents (`<!doctype html>`, `<meta charset="utf-8">`, inline `<style>`, no `<script>`, no external URLs in `src`/`href` except local `/?...` links).
- `render_index`: GitHub status banner including `state.github_message`; `scan_problem` and `manifest_problem` banners when present; open PR submissions listed with PR number, title, author, reference, validation verdict and problem codes; local records listed with reference link `/?record=<url-encoded reference>`, channel, validation/problems, promoted marker with level/by/on/PRs, detected PR when present; link to `/?refresh=1`.
- `render_detail`: when `detail is None`, shows a not-found message, any `errors` and `notice`, and a back link, with no form; otherwise shows:
  - For a valid local record: summary fields (reference, created, task, dataset id/split, model, form, proof marker), metrics table (`metric`, mean, `n_defined`), counts, tokens, cost, validation problems if any.
  - For an invalid local record: problem codes and no promotion form.
  - For an open PR preview: PR number/title/author, validation verdict/problems, summary when valid, an explanation that the record must be local to be promoted, and no promotion form.
  - Promotion form (`<form method="post" action="/promote">`) only for a valid, local, non-proof record when `state.manifest_problem is None`; hidden `token` and `record`; fields `level` (select `curated`/`reproduced`), `by` text, `on` text, `basis_record` text, `basis_pull_request` number, `record_pull_request` number, prefilled from `form` (missing keys read as `""`); errors list; notice; detected PRs labelled `detected` next to their inputs when the form value equals a detected PR and no existing promotion supplied it.
  - Basis candidate list with each candidate reference, its key, its detected PR, and a link `/?record=<subject>&basis=<candidate>`; candidates whose key equals the subject's key marked `same public key`.
  - Removal form (`<form method="post" action="/remove">`, hidden `token` and `record`, button `Remove promotion`) only when the local record is promoted.
- All dynamic strings pass through `html.escape(value, quote=True)`; URL query values are built with `urllib.parse.quote`.

- [ ] **Step 1: Write failing renderer tests**

Create `scripts/tests/test_ai_eval_dashboard.py` with a state helper built through `review.build_state` on the synthetic `Records` fixture (reuse `tree`, `Records`, and a `FakeGitHub` from Task 2/3 patterns). Add:

```python
def test_index_escapes_untrusted_text_and_shows_banners(records):
    state = build_state(records.reports, offline=True, datasets_root=records.root)
    html = render_index(state)
    assert "offline" in html.lower()
    assert "<script" not in html.lower()
    # with a fake preview titled "<script>alert(1)</script>": html contains "&lt;script&gt;" and not the raw tag


def test_detail_valid_local_prefills_promotion_form(records):
    state = ...  # one local submission record with detected_pr=102, basis candidate detected_pr=101
    detail = detail_for(state, "submissions/subject.public.json")
    form = initial_form(detail)
    html = render_detail(state, detail, token="tok", form=form)
    assert 'action="/promote"' in html
    assert 'name="token" value="tok"' in html
    assert 'name="record_pull_request" value="102"' in html
    assert "detected" in html
    assert "/?record=submissions%2Fsubject.public.json&basis=published%2Fbasis.public.json" in html


def test_detail_preview_and_invalid_have_no_promotion_form(records):
    ...
    assert 'action="/promote"' not in render_detail(
        state, preview_detail, token="t", form={"record": "submissions/new.public.json"}
    )
    assert 'action="/promote"' not in render_detail(
        state, invalid_detail, token="t", form={"record": "submissions/broken.public.json"}
    )
```

Also test: `render_detail` with `detail=None` has no form; an existing promoted record shows removal form and prefilled promoted fields; metrics table contains a mean and `n=` count; problem codes rendered; notices/errors rendered; no `<script` for any dynamic field (title, author, reference, error strings, notice).

- [ ] **Step 2: Run tests to verify failure**

Run: `just test-file scripts/tests/test_ai_eval_dashboard.py -k "index or detail"`
Expected: FAIL (module missing).

- [ ] **Step 3: Implement `dashboard_page.py`**

Implement shared helpers (`_escape`, `_page`, `_summary`, `_form_value`), `render_index` and `render_detail` per contract. Inline CSS only.

- [ ] **Step 4: Run the renderer tests**

Run: `just test-file scripts/tests/test_ai_eval_dashboard.py -k "index or detail"`
Expected: all pass.

- [ ] **Step 5: Commit after the review is green**

`chore(ai-eval): render review dashboard page` with the `Assisted-by:` trailer.

---

### Task 5: Loopback HTTP server, CLI subcommand, docs

**Files:**
- Create: `scripts/ai_eval/dashboard.py`
- Modify: `scripts/ai_eval/__main__.py` (parser around lines 53-124, `main()` dispatch around lines 586-631)
- Modify: `scripts/tests/test_ai_eval_dashboard.py`
- Modify: `scripts/ai_eval/README.md`, `docs/superpowers/reports/ai-eval/README.md`

**Interfaces:**
- Consumes: `review.build_state`, `review.detail_for`, `review.initial_form`, `review.promote`, `review.remove`, `review.ReviewError`, `review.DashboardState`, `dashboard_page.render_index`, `dashboard_page.render_detail`, `github.GitHubSource`, `github.GitHubClient`, `github.detect_repository`, `github.github_token`, `github.GitHubError`.
- Produces in `scripts/ai_eval/dashboard.py`:
  - `MAX_FORM_BYTES = 16_384`
  - `CSP = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"`
  - `@dataclass(frozen=True) class DashboardConfig: root: Path; repository: str | None = None; port: int = 8765; offline: bool = False`
  - `@dataclass(frozen=True) class DashboardContext: root: Path; token: str; client: GitHubSource | None; offline: bool; datasets_root: Path`
  - `create_server(config: DashboardConfig, *, token: str | None = None, client: GitHubSource | None = None, datasets_root: Path = FIXTURES) -> HTTPServer` (the returned server has attribute `context: DashboardContext` and binds `("127.0.0.1", config.port)`; port `0` allowed; `config.port` outside `0..65535` → `ValueError("invalid_arguments")`; when `client is None` and not offline, detect repository and construct `GitHubClient(repo, token=github_token())`; token defaults to `secrets.token_urlsafe(24)`)
  - `run_dashboard(root: Path, *, repository: str | None = None, port: int = 8765, offline: bool = False, datasets_root: Path = FIXTURES) -> int` (prints `http://127.0.0.1:<port>/`, serves until `KeyboardInterrupt`, closes server and client, returns 0; `OSError` from bind → `ValueError("address_unavailable")`)
- CLI: `dashboard` subcommand with `--root` (Path, default `REPORTS`), `--repo`, `--port` (int, default 8765), `--offline` (store_true). `main()` branch validates port `0..65535` (`ValueError("invalid_arguments")`), lazily imports `.dashboard`, returns `run_dashboard(args.root, repository=args.repo, port=args.port, offline=args.offline)`.

**HTTP contract pinned:**
- Routes: `GET /` index; `GET /?record=<ref>[&basis=<ref>][&refresh=1][&saved=1][&removed=1]` detail (`refresh=1` calls `client.clear_cache()`; unknown record renders detail with `detail=None` and status 404; notices map saved→`Promotion saved.`, removed→`Promotion removed.`); `POST /promote`; `POST /remove`; any other path 404.
- Every request: `Host` header must be exactly `127.0.0.1:<port>` or `localhost:<port>` (port from the bound server), else 403.
- Every POST, before touching files: `Origin` must equal `http://<Host>` (else 403); `Content-Type` media type must be `application/x-www-form-urlencoded` (else 403); `Content-Length` must be present and a non-negative integer (else 400) and ≤ `MAX_FORM_BYTES` (larger → 413); body must decode as UTF-8 and parse with `urllib.parse.parse_qs(..., keep_blank_values=True)` (decode error → 400); form `token` must match the server token with `secrets.compare_digest` (else 403).
- `POST /promote` reads form fields `record`, `level`, `by`, `on`, `basis_record`, `basis_pull_request`, `record_pull_request`; PR fields convert with a strict positive-integer parser (invalid → `0`, which `review.promote` rejects as `invalid_curated`); on `ReviewError` rebuild state/detail and render detail with status 422, submitted form values and `errors=e.problems`; on success 303 to `/?record=<quote(record, safe="")>&saved=1`.
- `POST /remove` reads `record`; on `ReviewError` re-render detail 422; on success 303 to `/?record=<quote(record, safe="")>&removed=1`.
- All responses send `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Content-Security-Policy: <CSP>`, `Content-Length`, and (for HTML) `Content-Type: text/html; charset=utf-8`; no CORS headers. 303 responses have empty body.
- GET handlers never write; POST handlers never call GitHub.
- Server uses single-threaded `http.server.HTTPServer` + `BaseHTTPRequestHandler` so manifest writes cannot race.

- [ ] **Step 1: Write failing server/CLI tests**

Append to `scripts/tests/test_ai_eval_dashboard.py`. Add a fixture that starts a server:

```python
@pytest.fixture
def running(records):
    server = create_server(
        DashboardConfig(root=records.reports, port=0, offline=False),
        token="test-token",
        client=FakeGitHub(...),
        datasets_root=records.root,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", server.context.token
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=5)
```

Cover at least:

```python
def test_promote_via_post_updates_manifest_report_and_redirects(running, records):
    base, token = running
    with httpx.Client(base_url=base, trust_env=False) as client:
        response = client.post("/promote", data={
            "token": token, "record": "submissions/subject.public.json",
            "level": "curated", "by": "Maintainer", "on": "2026-12-29",
            "basis_record": "published/basis.public.json",
            "basis_pull_request": "101", "record_pull_request": "102",
        }, headers={"Origin": base}, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"].endswith("?record=submissions%2Fsubject.public.json&saved=1")
        detail = client.get("/?record=submissions%2Fsubject.public.json&saved=1")
        assert detail.status_code == 200 and "Promotion saved." in detail.text
    assert json.loads(records.manifest.read_text())[0]["by"] == "Maintainer"
    assert (
        "curated by Maintainer on 2026-12-29; PR #102; basis "
        "`published/basis.public.json` (PR #101)"
    ) in (records.reports / "RESULTS.md").read_text()


def test_invalid_promotion_returns_422_and_keeps_files(running, records):
    # bad by value or reproduced_same_pull_request; assert 422, code in body, manifest bytes unchanged, no RESULTS.md created
    ...


def test_post_requires_host_origin_token_and_content_type(running, records):
    # wrong Host (http.client with Host: evil.test) -> 403
    # wrong Origin -> 403
    # wrong/missing token -> 403
    # Content-Type application/json -> 403
    # body > MAX_FORM_BYTES -> 413
    # missing required fields -> 422 with invalid_curated and files unchanged
```

Also test: GET detail prefills detected values and "use as basis" link; GET unknown record → 404 with no form; removal via POST updates manifest and RESULTS and redirects `removed=1`; GET `/?refresh=1` clears fake client cache; security headers and CSP on index; `create_server` with `config.port=70000` raises `invalid_arguments`; CLI `cli.main(["dashboard", "--port", "70000"])` returns 2 without serving; parser defaults `root == REPORTS`, `port == 8765`, `offline is False`; `render_index`/detail escaping tests from Task 4 stay green.

- [ ] **Step 2: Run tests to verify failure**

Run: `just test-file scripts/tests/test_ai_eval_dashboard.py`
Expected: FAIL (module missing).

- [ ] **Step 3: Implement `dashboard.py`**

Implement config/context, `create_server`, `run_dashboard`, handler with host/origin/token/content checks, routes, redirects, security headers, and body/form helpers. Keep HTML rendering in `dashboard_page.py`; handler only selects detail/form/notice/errors and status codes.

- [ ] **Step 4: Wire the CLI subcommand**

In `scripts/ai_eval/__main__.py`: add the `dashboard` subparser next to `report`; in `main()` add the branch after `report` (before `human`), inspect `args.command`, validate the port, lazily import `.dashboard`, and return `run_dashboard(...)`. Do not change the Justfile.

- [ ] **Step 5: Run the dashboard tests**

Run: `just test-file scripts/tests/test_ai_eval_dashboard.py`
Expected: all pass.

- [ ] **Step 6: Update documentation**

In `scripts/ai_eval/README.md` add a `dashboard` bullet to `## Commands` naming flags `--root`, `--repo`, `--port`, `--offline`, token variables `GH_TOKEN`/`GITHUB_TOKEN`, loopback-only binding, read-only GitHub use, preview-only open PR submissions, and that promotion writes `curated.json` and `RESULTS.md`. In `docs/superpowers/reports/ai-eval/README.md`, add one sentence in the report/curating section describing `just ai-eval dashboard` as the local maintainer review and promotion tool that reads open submission PRs and writes only `curated.json` and `RESULTS.md`.

- [ ] **Step 7: Run the affected ai_eval suites and the fast gate after review is green**

Run:
```bash
just test-file scripts/tests/test_ai_eval_github.py
just test-file scripts/tests/test_ai_eval_review.py
just test-file scripts/tests/test_ai_eval_dashboard.py
just test-file scripts/tests/test_ai_eval_report.py
just test-file scripts/tests/test_ai_eval_validate.py
heavy-slot run "ai-eval review dashboard" -- just check
```
Expected: all pass. No E2E is owed (developer-tool exception, CONSTRAINTS rule 2).

- [ ] **Step 8: Commit after the review is green**

`chore(ai-eval): serve loopback review dashboard and document it` with the `Assisted-by:` trailer.
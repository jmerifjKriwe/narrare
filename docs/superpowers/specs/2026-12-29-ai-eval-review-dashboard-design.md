# AI-eval review dashboard — design

Date: 2026-12-29
Status: design, written in plan mode. To be moved to
`docs/superpowers/specs/2026-12-29-ai-eval-review-dashboard-design.md` by the build session.

## Intent

Maintainers review AI-eval submissions and record maintainer promotions in
`docs/superpowers/reports/ai-eval/curated.json`. Today that review is entirely manual:
`just ai-eval validate` checks one projection, the report renders the manifest, and
PR numbers and the manifest entry are edited by hand. A small local dashboard should
show open PR submissions and local records, run the existing validation, and write a
validated promotion or removal to `curated.json` and `RESULTS.md`.

## Goals

- Find open GitHub pull requests that add or change files under the eval reports'
  `submissions/` directory, read those projections from the PR head, and show their
  validation result next to local `published/` and `submissions/` records.
- Prefill pull-request numbers for a record and for a chosen basis record from GitHub,
  marked as detected and editable. The maintainer confirms attribution; the tool never
  claims verification.
- Promote a locally present record into `curated.json` (level, maintainer label, date,
  basis record, both PR numbers), or replace/remove an existing entry, using the exact
  rules the report loader already enforces.
- Offer `just ai-eval dashboard` as an advisory developer tool: loopback-only, no gate,
  no product route.

## Non-goals

- No product UI, no route under `web/` or `app/`, no schema or migration.
- No eval runs, no model calls, no upload or creation of PRs, comments, commits or
  pushes. The dashboard reads GitHub and writes local files only.
- No A/B or statistical comparison of public records; `compare`/`aggregate` refuse
  them and this change does not lift that.
- No embedding-eval dashboard, no local `runs/` browser.
- No raw/local record submission, no secret handling beyond reading a GitHub token from
  the environment.

## Constraints

- ADR-105 and §H: evaluation stays a small, optional, manual layer. No paid calls, no
  mandatory gate, a report never changes shipped defaults. The dashboard is maintainer
  tooling; per CONSTRAINTS rule 2 it owes unit/integration tests, never an E2E.
- `scripts/ai_eval` imports nothing from `app/` and uses the standard library plus
  `httpx` (already present for the portable adapter). No new dependency.
- The server is standard-library HTTP bound to `127.0.0.1` only; the page is single-file
  HTML rendered on the server with inline CSS and **no JavaScript**, no external
  assets. Forms submit standard POST requests.
- Contributed projections are untrusted data: parse and validate only, never execute,
  and never forward local records or environment data to GitHub. GitHub calls are GET
  only.
- Single source of truth for validation and manifest rules stays `validate.py` and
  `report.py`; the dashboard reuses them instead of duplicating their rules.

## Approaches considered

- **GitHub via `gh` CLI vs direct REST with `httpx`** — direct REST chosen. It keeps
  transport testable through `httpx.MockTransport`, needs no subprocess parsing, and
  avoids depending on `gh` being installed. Cost: the tool reads `GH_TOKEN` or
  `GITHUB_TOKEN` itself and must format HTTP errors without leaking credentials or
  URLs.
- **Client-side dashboard vs server-rendered forms** — server-rendered HTML with plain
  POST forms chosen. It needs no JavaScript harness, no build step and no browser test;
  every action is exercised through the same HTTP handlers the integration tests call.
  The page reloads after an action, which is acceptable for a local maintainer tool.
- **Static HTML export vs local server** — local server chosen because the user asked
  for reviewing submissions and lifting them into `curated.json` as dashboard actions.

## Behaviour

### Command and server

`just ai-eval dashboard [--root PATH] [--repo OWNER/NAME] [--port N] [--offline]`
(`--root` defaults to `docs/superpowers/reports/ai-eval`, `--port` to 8765, `0` picks
an ephemeral port). It binds `127.0.0.1` only, prints the URL, and serves until
interrupted. No browser auto-open.

### GitHub source

- Repository: `--repo owner/name` if given; otherwise read the Git remotes and parse
  GitHub URLs (HTTPS and SSH forms). Prefer a remote named `narrare`; otherwise the
  first GitHub remote in name order. No assumption that a remote is called `origin`.
  If none is found GitHub is reported unavailable and the local view still works.
- Token: `GH_TOKEN` if non-empty, else `GITHUB_TOKEN`. Without a token requests are
  made unauthenticated; a failed GitHub call degrades to a banner naming the reason
  (status code or unreachable), never a traceback and never a token or URL.
- Client: base `https://api.github.com`, `timeout=10s`, `follow_redirects=False`,
  `trust_env=False`, headers `Accept: application/vnd.github+json`,
  `X-GitHub-Api-Version: 2022-11-28`, a fixed User-Agent, and Bearer token when present.
- Open submission PRs: list open PRs (paginated, capped at 500), then each PR's files
  (paginated); keep files whose repo path matches
  `<eval-reports-prefix>/submissions/<name>.json` and whose status is not removed. Read
  each file from the PR head repository and head SHA through the contents API with raw
  media type, stopping after `MAX_EXPORT_BYTES + 1` bytes so an oversized file is
  reported by validation as `too_large`.
- PR for a path: for a local record (`published/…` or `submissions/…`) and for basis
  candidates, list commits touching the repo path (newest 5) and ask each commit for
  its associated pull requests; take the first PR number found. No result means no
  prefill. Results are cached in the client for the server session; `?refresh=1`
  clears the cache.
- The repo path prefix is `docs/superpowers/reports/ai-eval` (constant). `--root` only
  moves the local directory; GitHub lookups still use the repository path.

### Review state

- `build_state` loads the local manifest with `load_curated`; if it is invalid the
  dashboard shows `manifest_problem` and disables promotion/removal until the manifest
  is fixed (rewriting an invalid manifest could delete decisions).
- Local records are scanned in `published/` and `submissions/` with the report's
  record reader. Invalid files appear with their problem codes; valid records show a
  summary (reference, key, created, task, dataset and split, execution form, model
  label/hash, metric means with `n_defined`, counts, tokens, known cost), whether they
  are a proof form, their existing promotion, and the detected PR number.
- Open PR submissions are validated from their bytes with the `submissions` channel.
  They are **preview only**: they cannot be promoted while the file is not present in
  the local tree, because `curated.json` must reference a record the report loader can
  read. Once the PR is checked out or merged locally the record becomes promotable.
- Basis candidates for a record are local, valid, non-proof records other than itself;
  candidates with the same `public_key` are marked as the reproduction-compatible ones.
- GitHub failure or `--offline` only affects the GitHub parts: local records, manifest
  and promotion remain available; PR numbers are entered by hand.

### Promotion, replacement and removal

- A promotion is validated before anything is written: the record must exist locally
  and not be a proof record; the candidate entry must pass the manifest parser and
  the same cross-record decision rules as the report (`curated` or `reproduced`;
  `reproduced` requires a different supporting record with the same `public_key` and
  distinct PR numbers; neither record may be a proof form; basis record differs from
  the promoted record; `by` is a publish label without secret patterns; `on` is a real
  date).
- The complete candidate manifest is checked, including every existing entry, so an
  edit cannot silently invalidate another decision. An existing entry for the same
  record is replaced in place; a new one is appended.
- On success `RESULTS.md` is rendered from the candidate manifest first, then
  `curated.json` is replaced atomically and `RESULTS.md` is written atomically. The
  manifest file is refused if it is a symlink; the file must be a regular file if it
  exists. Read-only or failed writes return an error and leave the old files intact.
- Removal deletes the entry for a record, validates the remaining manifest, and
  regenerates `RESULTS.md` the same way. Removing a record that is not promoted is an
  error.

### HTTP surface and security

- `GET /` — index. `GET /?record=<reference>` — detail and promotion form;
  `?basis=<reference>` prefills the basis record and its detected PR; `?refresh=1`
  clears the GitHub cache; `?saved=1` / `?removed=1` show a notice.
- `POST /promote` — form fields: hidden `token`, `record`, `level`, `by`, `on`,
  `basis_record`, `basis_pull_request`, `record_pull_request`. On validation error
  re-render the detail with status 422, the error codes and the submitted values. On
  success 303 to the detail with `?saved=1`.
- `POST /remove` — fields `token`, `record`. 303 to the detail with `?removed=1`.
- Every request: the `Host` header must be `127.0.0.1:<port>` or
  `localhost:<port>`, else 403. Every POST additionally requires an `Origin` equal to
  `http://127.0.0.1:<port>` (or `http://localhost:<port>` matching the Host), the
  per-process random session token (constant-time compare), content type
  `application/x-www-form-urlencoded`, and a body no larger than 16 KiB; else 403/413.
  Responses carry `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: same-origin` (browsers send `Origin: null` for form POSTs
  under `no-referrer`, which the strict Origin check would reject) and a CSP
  with `default-src 'none'`,
  `style-src 'unsafe-inline'`, `form-action 'self'`, `frame-ancestors 'none'`. No CORS
  headers.
- Only GET routes exist to GitHub; POST handlers never call GitHub.

### Page

- Server-rendered HTML, all dynamic text escaped with `html.escape(quote=True)`, no
  scripts, no external resources, inline stylesheet.
- Index: GitHub status banner (ok / unavailable message / offline / no repository),
  open PR submissions grouped by PR with validation verdict and problem codes, local
  records with channel, validation status, promotion state and detected PR, and a
  pointer to the manifest problem when present.
- Detail: summary table for a valid record (or problem list for an invalid one, or an
  open-PR preview with the not-yet-local explanation), current promotion text, basis
  candidate list with detected PR numbers and "use as basis" links, and the promotion
  form. PR inputs are prefilled from detected values or the existing promotion and are
  labelled as detected when they came from GitHub. Removal appears only for an already
  promoted record. `level` defaults to `curated`; `on` defaults to today; `by` starts
  empty.

## Testing and verification

- `scripts/tests/test_ai_eval_github.py`: URL/remote parsing (HTTPS, SSH, remote
  preference, `--repo`), token precedence, open PR discovery filtering and pagination,
  raw head content cap, PR-for-path lookup and cache, and sanitized errors — all through
  `httpx.MockTransport`.
- `scripts/tests/test_ai_eval_review.py`: state from a synthetic fixture tree with
  valid/invalid/proof records, open PR previews, manifest errors, basis candidates,
  detected prefill; promotion success, replacement, removal, rejection of missing local
  record, proof records, `reproduced` with wrong key or same PR, invalid or secret-like
  maintainer labels, invalid date; atomic writes and untouched files after failures.
- `scripts/tests/test_ai_eval_dashboard.py`: start the server on an ephemeral loopback
  port with an injected fake client; GET index/detail/escaping; POST promote/remove with
  session token and Origin; 403 for wrong Host/Origin/token/content type, 413 for
  oversized body; CSP headers; symlink manifest refusal.
- Run the focused suites and `just test-file` for touched existing modules; existing
  ai_eval tests must stay green. No E2E.

## Documentation

- `scripts/ai_eval/README.md`: add `dashboard` to the command list with its flags,
  token variables and loopback-only note.
- `docs/superpowers/reports/ai-eval/README.md`: mention the maintainer dashboard in the
  report/curation flow.

## Left to the builder

- Visual styling, wording of notices and error messages, and layout details.
- Choice of page size for GitHub pagination beyond the fixed cap and cache structure.
- Internal helper decomposition and exact test fixture names within the named modules.

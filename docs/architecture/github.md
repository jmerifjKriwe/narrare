# The GitHub surface — a map

**Status:** as configured on 2026-12-21 (first captured 2026-11-05) (the [GitHub platform design](../superpowers/specs/2026-11-05-github-platform-design.md) and the [tag-driven release design](../superpowers/specs/2026-11-30-tag-driven-release-design.md) are the record of the decisions and their reasons; this page is the map of what now exists, not a second rulebook)

What lives here: `.github/workflows/` (the workflows), `.github/actions/` (the
composite setup and the `release-pr` detector), `.github/dependabot.yml`, the
repository settings and the main ruleset. Everything below describes state —
why each piece is shaped the way it is lives in the design spec, not here.

## Workflow map

| File | Triggers | Jobs | Blocks merge |
| --- | --- | --- | --- |
| `ci.yml` | `pull_request` (unfiltered), `push: main` (`paths-ignore: assets/**, docs/screenshots/**`), `workflow_dispatch` | `lint-types` (calls `_lint.yml`), `changes` (calls the `release-pr` composite action), `tests` (calls `_test.yml`), `frontend`, `sonar` (judged by `ci-required`, ADR-104), `build`, `video-check`, `e2e-suites` (matrix, calls `_e2e.yml`), `dependency-review` (PR only), `workflow-lint`, `ci-required` | yes — `ci-required` is one of the ruleset's required checks |
| `release-gates.yml` | `pull_request`, `pull_request_review: [submitted, dismissed]` | `changes` (calls the `release-pr` composite action), `version-bump` (release PR only), `container`, `container-gates` (calls `_container-gates.yml`; approved release PR only), `release-gates-required` | yes — `release-gates-required` is one of the ruleset's required checks; it reports green on a non-release PR so every PR carries it |
| `nightly.yml` | `schedule` (daily 03:17 UTC), `workflow_dispatch` | `gate`, `audit`, `lint-types`, `tests`, `frontend`, `build`, `container` (build + smoke, no push), `e2e-suites` (every capability), `nightly-result` | no — a red run reports through the [`ci/nightly` issue](#the-nightly-and-its-audit) |
| `release-please.yml` | `push: main` (`paths-ignore: assets/**, docs/screenshots/**`), `workflow_dispatch` | `release-please`, `notify-failure` (open, update or close the `ci/release-please` issue) | no |
| `codeql.yml` | `pull_request` (every PR), `push: main` (code paths), `schedule` (weekly, Sunday 06:07 UTC), `workflow_dispatch` | `analyze` (matrix: `python`, `javascript-typescript`, `actions`) | no — advisory |
| `scorecard.yml` | `schedule` (weekly, Sunday 07:11 UTC), `push: main`, `branch_protection_rule`, `workflow_dispatch` | `analysis`, `notify-failure` (open, update or close the `ci/scorecard` issue on push and weekly runs) | no — advisory |
| `pins.yml` | `schedule` (monthly, 1st 08:23 UTC), `workflow_dispatch` | `check` | no — advisory; reports through the [`ci/tool-pins` issue](#dependabot) |
| `fuzz.yml` | `schedule` (weekly, Sunday 05:17 UTC), `workflow_dispatch` | `fuzz`, `notify-failure` (open, update or close the `ci/fuzz` issue on weekly runs) | no — advisory |
| `mutation.yml` | `schedule` (monthly, 1st 04:17 UTC), `workflow_dispatch` | `mutation` (mutmut over `app/kernel`, report artifact), `untested` (the map of functions no test reaches), `notify-failure` (open, update or close the `ci/mutation` issue on monthly runs) | no — advisory |
| `screenshots.yml` | `push: main`, `schedule` (weekly, Sunday 06:00 UTC), `workflow_dispatch` | `decide` (whether a commit owes a regeneration), `screenshots` (regenerate the README images and push them straight to `main` with the App token), `notify-failure` (open, update or close the `ci/screenshots` issue on push and weekly runs; a decide-skip reports nothing) | no — advisory; deliberately not a required check |
| `demo-videos.yml` | `workflow_dispatch`, `push: main` (a push regenerates only when a non-merge commit in its range carries the `Demo videos: regenerate` footer) | `decide` (whether the event asked for a run), `render` (matrix, one film per recipe, plus review sheets), `publish` (collect the films and push them straight to `main` with the App token), `notify-failure` (open, update or close the `ci/demo-videos` issue on push runs; a decide-skip reports nothing) | no — advisory; deliberately not a required check |
| `publish.yml` | `push: tags: ['v*']`, `workflow_dispatch` (a tag input) | `resolve` (checkout the tag, wait for its draft, resolve the identity), `container` (build, size ceiling, smoke, push the candidate, emit its digest), `container-gates` (calls `_container-gates.yml` on the tested digest), `publish` (sign, attest and verify the tested digest, promote the immutable version tag, record the digest, attach the digest-pinned compose asset, publish the draft last), `shared-tags` (recompute `:latest` and every active `:<major.minor>` line and set the Latest designation on the newest published release in the global lane), `notify-failure` (open, update or close the `ci/publish` issue for the tag) | no — a failed publish leaves the Release a draft, fails the run and reports through the `ci/publish` issue |

`publish.yml` builds the release image from the tag itself. `resolve` reads the
tag's Release and waits for its draft, then resolves the version, commit, image
and candidate from the tag; `container` builds, enforces the 450 MB ceiling,
smoke-starts it, pushes the candidate as `:sha-<commit>` and emits the pushed
registry digest. `container-gates` receives `image@digest` and the four gates
pull that digest-pinned image, never the mutable candidate tag. The `publish`
job works on the tested digest only: it signs it keyless with cosign, attests
the Syft SBOM and build provenance with that subject digest, verifies all three
against the workflow identity before any tag moves, then promotes
`:<version>` from the digest. An existing version tag naming other bytes is
refused; one already naming the digest resumes idempotently, and every move is
read back and compared. It records the digest in the draft notes, renders
`docker-compose.release.yml` with `scripts/release_compose.py` from the tested
digest (never by resolving a tag), uploads it to the still-draft Release as
the `docker-compose.release.yml` asset with `--clobber`, and publishes the
draft as its last step with `--draft=false --latest=false`. `publish`
carries no job-level concurrency lane and runs in the `release` environment;
that environment currently has no protection rules, so publication is automatic
once every gate succeeds — the human gate is the release-PR approval and the tag
push, not a reviewer here.

`shared-tags` runs after `publish` and owns the global, non-cancelling
concurrency group `publish-promote`. Inside that lane it lists the package's
active GHCR version tags and recomputes the shared tags from them: strict
`MAJOR.MINOR.PATCH` tags only (aliases, `sha-*`, prereleases and malformed tags
are ignored; a malformed candidate fails closed), with the candidate's own
published version included. For the newest version overall it resolves the
digest from that version tag and moves `:latest` to it; for every active
`MAJOR.MINOR` line (including the candidate's own) it resolves the digest of
that line's newest version from its version tag and moves `:<major.minor>` to
it. Every move uses `imagetools create --prefer-index=false`, skips a target
that already names the digest, and is read back and compared. GitHub Latest is
chosen separately from the active package tags: the newest published
(non-draft) release from `gh release list --exclude-drafts` is marked Latest
with `gh release edit v<newest-published> --latest=true`, so a newer version
tag whose draft publication failed is never selected (other releases were
already published with `--latest=false`). The package read uses
the organization package endpoint with `state=active`; a user-owned repository
uses the bare user endpoint, which takes no query parameters and lists public
packages only, so a private user package fails the job closed. Because the
decision is recomputed from active version tags inside the lane, a late or older
run never downgrades a shared tag or the Latest designation. A displaced
waiting run that GitHub cancels from the pending slot is harmless when the
executing run lists the displaced release's published version tag and places
`:latest` and every active line's shared tag accordingly, so the displaced
release's `:<major.minor>` line is moved too. A running job can list tags
before the displaced release publishes, and the replacement pending job may
fail before selection; the running job then cannot update the displaced
release's line tag, so operators should check the shared tags and rerun the
failed `shared-tags` job when needed. A failure in `shared-tags` leaves the version tags and
published Releases as they are (shared tags may be partially updated when a
failure follows earlier moves) and is reported by `notify-failure`; rerun the
failed `shared-tags` job rather than the whole workflow, because a whole rerun
reaches `resolve`, which rejects an already-public Release. A retry or a later
release recomputes the shared tags and skips any already matching. A
failure before the final publish step of `publish` leaves the Release a draft.
Within `publish.yml`, no release image is built before the tag or a second time
after it. The approval-triggered `release-gates.yml` candidate remains a
separate pre-merge gate and is not the image this workflow promotes.
`notify-failure` reports the result per tag, covering `shared-tags` as well as
the earlier jobs: a run that does not go green opens or comments on a
`ci/publish` issue titled with the tag, a green run for that same tag closes
it, and a cancelled run is silent.

`screenshots.yml` and `demo-videos.yml` publish by direct push, not through a
pull request (2026-12-20, [media direct-push design](../superpowers/specs/2026-12-20-media-direct-push-design.md),
decisions 1 and 2). Each publish job leaves only its own output in the
worktree — `assets/screenshots` plus `docs/screenshots`, or `assets/video` —
and `scripts/media_push.py` publishes it with a `Captured-from` trailer
naming the revision that produced the assets — for the films `github.sha`,
the render checkout's commit, never the publish checkout, which is `main` —
fetches `main` and refuses to overwrite a newer capture (main's last recorded
capture wins, and the run exits 0 with a notice). It builds the publication
directly on fetched main: the publication stages exactly what the capture
owns - the worktree's changes and deletions under the family paths, its
brand-new files, the selected frames passed as `--assert` (the decide
selection on a push; nothing on a dispatch or schedule, whose checkout is
`main`) and the record - so an unselected frame keeps fetched main's version
instead of being reverted to the run's older checkout bytes, main-side files
the capture never had are left alone, and a rebase with its conflicts does
not exist. It pushes `HEAD:main` and repeats the
fetch-to-push sequence up to three times when the push is rejected. Nothing
forces: a rejected push is retried, and a no-op capture or render publishes
only the family's `.captured-from` record commit when the capture base moved
but no byte did (a change to no frame or film, and only that record commit
when nothing else moved either), and nothing at all once the record already
names the capture. The push carries the release-please App token
because that App is the ruleset's bypass actor; the payload is generated,
deterministic output with no review value, so the assets are deliberately
reviewed nowhere. A media-only push then costs nothing downstream:
`ci.yml` and `release-please.yml` ignore `assets/**` and `docs/screenshots/**`
under `push: main` only — never under `pull_request`, whose required checks
must report — so no CI run and no release-PR rewrite follows, while
`scorecard.yml` stays unfiltered (whole-tree by design, and cheap).

`_lint.yml`, `_test.yml` and `_e2e.yml` declare no trigger of their own
(`on: workflow_call` only): each defines one job (`lint-types`, `tests`,
`e2e`) and runs only when called — `ci.yml` and `nightly.yml`
call them with the same job names, so aggregators never had to rename a
gate. `_container-gates.yml` is the same shape with four jobs
(`container-e2e`, `container-upgrade`, `container-external`, `container-readiness`), called by
`publish.yml` and `release-gates.yml` behind their `container` builds. The Postgres service (pinned by digest, `pg19`) and the Playwright
cache live inside the reusables; the composite in `.github/actions/setup`
carries uv, Python, the locked sync, pnpm, Node and just, one place for the
versions — with `python: false` and `node: false` for the jobs that need
only the other half (`frontend` and `build` take no Python). Its frozen
`pnpm install` covers the root workspace's lock only, so `video-check`
installs `video/pnpm-lock.yaml` itself before `just video-check` lints,
typechecks and unit-tests the standalone renderer. That job runs on every
normal event with no path filter, like `frontend` and `build`:
`ci-required` treats a skipped required job as a broken graph.

Three named, deliberate shapes a reader should not "fix":

- **The `./` vs `$/` trade.** Every internal `uses:` is written
  `./.github/...` with a `zizmor: ignore[self-repository]` comment. zizmor
  prefers the `$/{...}` self-repository template, and the pinned actionlint
  (kjanat/actionlint 1.17.1) has not been probed for that syntax; upstream
  rhysd/actionlint#732 is still open. This gate needs both probes green
  together, so the suppressions stay. Flip to `$/` when either trigger fires:
  1. the pinned actionlint is proven to accept `$/` (a local probe against
     the tree) and the suppressions are dropped together, or
  2. `sha_pinning_required` (see settings below) rejects the `./`
     self-reference.
  The trade is commented at every site (`ci.yml`, `release-gates.yml`,
  `nightly.yml`, `_lint.yml`, `_test.yml`, `_e2e.yml`, `_container-gates.yml`).
  Placement rule for every suppression: an inline `# zizmor: ignore[...]` only
  works trailing on the exact flagged line (for example
  `run: |  # zizmor: ignore[github-env]` in `.github/actions/setup/action.yml`);
  a comment on its own line above the finding or above a `with:` block
  suppresses nothing. Explanatory prose can sit above as a normal comment.
- **Pin hygiene.** Actions are pinned by commit SHA with a trailing release
  comment; Dependabot's weekly `github-actions` group keeps them current.
  The values it cannot see are read from the tree by
  `scripts/check_pins.py` and reported monthly by `pins.yml` in one
  `ci/tool-pins` issue: actionlint's version comment **and** its GHCR image
  digest, zizmor's `version:` input, `pip-audit`, Syft's `syft-version:`,
  the `pgvector` image digests (the pg19 default and the pg17 control),
  the Postgres image digest, and `just`'s version pin. actionlint itself comes
  from the kjanat/actionlint fork: rhysd/actionlint is dormant — 1.7.12
  predates `concurrency.queue` (rhysd/actionlint#657) and the author's activity
  is in question (#719) — and the fork's 1.17.1 knows `queue: max`, verified
  locally. The same
  monthly run now also resolves every
  `owner/repo@<sha>` action pin against the GitHub API, so a SHA that never
  existed (a typo, a fabricated pin) reddens the run instead of waiting for
  the next release to notice. The check is advisory; a pin it cannot read or
  an upstream it cannot reach reddens the run rather than passing.
  Dependabot's `github-actions` updater reads `.github/workflows/**` only
  (dependabot-core#6949), so a second entry names `/.github/actions/*` and
  keeps the composite's five pins current too.
  The `pnpm` image digest is not in that list: `check_pins.py` asks GHCR only
  for the actionlint image, so `pnpm/pnpm` moves by hand — tag and
  `package.json`'s `packageManager` together, because pnpm otherwise follows
  `packageManager` into the registry and the pin becomes decoration.
- **The upgrade smoke's files, not pipes.** `container-upgrade` writes each
  API answer to `/tmp` and parses it from there. Piping `curl` into `python3`
  reads the same and costs the same, but Scorecard's `downloadThenRun` audit
  flags every `curl … | <interpreter>` without looking at the URL — it read
  the three local-container calls as unpinned downloads (alerts #18–#20).
  Keep the steps apart; a pipe there re-opens them and drops
  Pinned-Dependencies below 10.

## `ci-required` and `release-gates-required` — the required-check aggregators

The ruleset requires `ci-required` and `release-gates-required`; the
`SonarCloud Code Analysis` App check was removed on 2026-12-31. Sonar is
judged inside `ci-required` when the `sonar` job runs, so moving a gate between
workflows edits the ruleset once and then stays put. `ci-required`
covers the PR/push/dispatch work; a release PR still owes the dependency
review there, while every other heavy gate is a skip and the release gates
live in `release-gates.yml`. The two workflows share the
`.github/actions/release-pr` composite action, so the release-PR verdict has
one definition: the release branch in this repository, and a diff that touches
only `scripts/affected.py`'s RELEASE set.

`release-gates-required` judges three modes: a non-release PR (green, so the
required check is present on every PR), a release PR (`version-bump` must pass),
and a review of the release PR (approval and all four `container*` gates must
pass). The approval counts only from the repository owner
(`author_association == OWNER`); the repository is public and takes approving
reviews from anyone until *Settings → Moderation options → Code review limits*
is on, which is defense in depth the gate does not depend on. A `dismissed`
review starts a run and turns the release PR red until a fresh approval. An
approver's later `COMMENTED` review does not replace their verdict, but it
still starts a newer, red run on the release PR — the approval is the last
review a release PR receives. Comment runs do not cancel each other —
`cancel-in-progress` is off for reviews that are not owner approvals — because
the `always()` aggregator of a cancelled run reports red on the head it can no
longer judge; GitHub keeps one running and one pending comment run and
discards any further pending one without a job. Only the owner's approval joins
the `-approved` group; an approval from anyone else runs like a comment and
cannot cancel the owner's build. The tag-driven `publish.yml`
release remains separate: it builds and
promotes the tagged commit outside both aggregators. Both jobs run
`if: always()` (a skipped required check passes — the hole this closes) and
judge each result explicitly against the `needs` list they carry.

The verdicts — which skipped gate is owed, which result is red, and why — are
stated once, in the aggregator job comments in the two workflows. This page
does not repeat them: a second copy is a second thing to drift.

## `scripts/affected.py` — who owes which suite

One resolver, called by `ci.yml`'s `changes` job (PR: `--base <payload base
SHA>`, falling back to `origin/main` only when the payload SHA is absent;
push to main: `--none`, dispatch: `--all`) and by the nightly gate
(`--all`). Fail-open throughout: an unreadable range answers *every* suite,
never none; an unrecognized path owes every suite — an unknown change is a
reason to run more, not less. The one narrow, name-based exception *inside*
a `SHARED` surface and under its runner's collection root is the unit test
file below: `test_*.py` under `app/` (pytest collects `app` in
`pyproject.toml`; its second root, `scripts/tests`, is already inert), or
a basename under `web/` with a Vitest suffix (`.test.*` or `.spec.*`) and
a non-empty stem (Vitest collects under `web/` in `web/vite.config.ts`).
It runs in the unit jobs and is executed by no browser leg, so it owes
nothing even though the surface around it owes every suite. The resolver
grants that exception only on a recognized `SHARED` surface under the
collection root of the runner its name belongs to. Outside that
eligibility there is no exception — a test name outside its runner's
root, or under an unknown root, still fails open like any shared or
unrecognized path, whether or not another package (for example `video/`,
with its own Vitest config) runs the file in its own unit job; and a file
under `tests/` that is not test-named (conftest, fakes) still fails open
to every suite: the resolver is a pure path function and does not inspect
imports. Stdlib only, so it runs before any `uv sync`.
The classes:

| Class | Paths | Owes |
| --- | --- | --- |
| `HARNESS` | `.github/workflows/`, `.github/actions/` | the smoke suite `settings` alone — proof the harness still works. Settings was fastest in the pre-rebuild PR #594 measurement; the tree now carries seven suites and those old timings are history. Fails open to every suite when no suite-owning capability carries the smoke |
| `TOOLING` | `web/scripts/`, `web/lib/test/` | nothing; checked before `SHARED` so build/test helpers do not masquerade as the web shell; the same narrow before-`SHARED` position holds for unit test files (next row) |
| *(a unit test file)* | `test_*.py` under `app/` (pytest's collection root), or a basename under `web/` (Vitest's collection root) ending in a Vitest suffix (`.test.*` or `.spec.*`) with a non-empty stem; inside a `SHARED` surface, with no `e2e` segment, outside `app/capabilities/` and not a shell-leg path | nothing; checked before `SHARED` — unit test files run in the unit jobs and no browser leg executes them. A file under `tests/` that is not test-named (conftest, fakes) is not covered and still fails open `SHARED`, and a test name outside its runner's collection root or under an unknown root is not eligible and fails open (shared surface or unrecognized), whether or not another package runs it in a unit job of its own |
| `SHARED` | the `SHARED` tuple in `scripts/affected.py` — this table keeps no copy | every suite |
| `RELEASE` | `pyproject.toml`, `uv.lock`, `CHANGELOG.md`, `.release-please-manifest.json`, `package.json`, `web/package.json`, `app/kernel/version.py`, `web/lib/api/openapi.json` | nothing, but only when a change touches *only* release files (checked first, before the shared overlaps) |
| `INERT` | `.bestpractices.json`, `docs/`, `README*`, `CHANGELOG.md`, `LICENSE`, `AGENTS.md`, `CONTRIBUTING.md`, `TESTING.md`, `scripts/`, `docker-compose*.yml`, `.pre-commit-config.yaml`, `.release-please-manifest.json`, `.github/` | nothing |
| *(a path under `app/capabilities/<name>/`)* | | that capability's suite only when `<name>` has both `capability.yaml` and `e2e/`; a known capability without `e2e/` owes the `settings` smoke suite; an unknown capability directory owes every suite |
| *(anything else)* | | every suite |

A `HARNESS` path beside any product path loses: the product path's answer
never runs fewer suites than the smoke. An explicitly unknown `--paths` scope
exits 2; an unknown changed file path still fails open to every suite.

## The ruleset (id 18702224) on `main`

| Element | State |
| --- | --- |
| Required status checks | `ci-required` and `release-gates-required`, strict (branches must be up to date). `SonarCloud Code Analysis` was required from 2026-12-21 until it was removed on 2026-12-31 because it never reports on docs-only PRs. Sonar is judged inside `ci-required` when it runs; the App decoration check may still appear on code PRs but is not required |
| Merge methods | `merge` only — squash and rebase are off |
| `pull_request` | 0 approvals (1 until 2026-12-20); `require_last_push_approval: false` (true until 2026-12-21); `dismiss_stale_reviews_on_push: true`; `require_extra_approval_for_unattributed_changes: true`; review-thread resolution required |
| `copilot_code_review`, `code_quality` | kept |
| `non_fast_forward`, `deletion` | kept |
| Bypass actor: repository admin | **kept** — the owner escape hatch, now a fallback rather than the ordinary path: with 0 required approvals an ordinary PR merges on the required checks and the review-thread resolution. Documented in the design spec, not a general gate |
| Bypass actor: the release-please App (Integration 5465757) | **added 2026-12-20** — its token pushes the screenshots and demo films straight to `main` (media direct-push design, decision 2). Deliberate accepted risk: a workflow holding that secret can rewrite `main` unchecked; accepted because the App is least-privilege (contents, pull requests and issues on this repository) and already authored the release PR |
| Bypass actor: the Dependabot integration (actor 29110) | **removed** — automated content merges like any other PR: green required checks, then the owner merges |

The 2026-12-20 change (media direct-push design, decision 2) dropped the
approval count from 1 to 0 and turned stale-review dismissal on. With a single
collaborator the 1-approval rule was satisfiable only by admin-bypass merges,
which skip every rule at once — the weakest outcome available. 0 approvals lets
an ordinary PR merge on the required checks and the review-thread
resolution instead; stale dismissal closes the rewrite-plus-stale-approval gap
if a second developer ever arrives, so a force-push invalidates earlier
approvals rather than carrying them past the gates. An owner edit on
2026-12-21 then turned `require_last_push_approval` off; on 2026-12-31
the `SonarCloud Code Analysis` App check was removed from the ruleset, leaving
`ci-required` and `release-gates-required` as the required checks with Sonar
judged inside `ci-required`;
`require_extra_approval_for_unattributed_changes` stays as it was.

## Repository settings

| Setting | State |
| --- | --- |
| `allowed_actions` | `selected`: GitHub-owned + verified creators + the explicit third-party allowlist — `astral-sh`, `pnpm`, `extractions`, `gitleaks`, `googleapis`, `softprops`, `docker`, `sigstore`, `ossf`, `zizmorcore`, `SonarSource`. A new third-party action is a one-line settings change |
| `sha_pinning_required` | `true` — the SHA pins this directory carries stop being convention and become enforced |
| `delete_branch_on_merge` | `false` |
| `allow_auto_merge` | `false` |
| "Allow GitHub Actions to create and approve pull requests" | off — why the release PR is authored by a GitHub App token and approved by a human: that approval is what starts the release container gates, and since 2026-12-20 it is a release-process step rather than a ruleset requirement |
| Secret scanning: `secret_scanning_non_provider_patterns`, `secret_scanning_validity_checks` | **`disabled`**, and not by choice. The repository is public and user-owned; GitHub offers both as Secret Protection features to organisation-owned repositories on Team/Enterprise. A repository PATCH answers 200 and leaves both `disabled` (re-probed 2026-11-05, issue #596), so no setting on this repository can turn them on, and non-provider patterns and validity checks are not running. Trigger: the repository moves under an organisation with Secret Protection, or GitHub makes the features repository-scoped |

## Sourcery — the review bot

The review bot is Sourcery; its review settings live in the Sourcery
dashboard, not in a repository file. Current state:

- Ignore title keywords: `chore: release` (a release PR moves version
  strings and the changelog; the human check there is the OpenAPI version
  contract in `tests`, not an AI review).
- Path filters: `app/generated/**`, `web/lib/api/**`, `web/dist/**`,
  `assets/**`, `**/*.lock`, `uv.lock`, `pnpm-lock.yaml`.
- Draft PRs: off. Review profile: Balanced. Base branch: `main`. Labels
  allowlist: empty.
- "Let Sourcery approve pull requests": **off** — a bot approval would
  satisfy the release PR's review gate for foreign PRs too, and before
  2026-12-20 it would also have satisfied the ruleset's 1-approval rule.
- The "Sourcery review" check is advisory: it names no context in either
  aggregator, so it never blocks a merge. The dependency review is what
  blocks a pull request; CodeQL — advisory like Sourcery — feeds the
  Security tab for triage.

The dead review-bot config file was deleted from the working tree on
2026-11-05 — its bot was replaced by Sourcery, which took over the review
check, and the file had stopped doing anything. Historical mentions in
`docs/architecture/decisions/`, the plans and the reports are records and
stay untouched.

## CodeQL (advanced setup)

`codeql.yml`, advanced-setup CodeQL replacing repository default setup, and
advisory — it names no context in either aggregator, so a finding is a triage
item, never a blocked merge.

- Languages: `python`, `javascript-typescript`, `actions` — one runner per
  language, `build-mode: none` inside each matrix entry.
- `queries: code-scanning` — the action's default suite and the equivalent
  of default setup's queries, so the migration changed *who runs* CodeQL,
  not *what it looks for*. (`default` is not a query pack the CLI resolves:
  `init` fails with "Query pack default cannot be found".)
  `security-and-quality` is deliberately deferred — raising the suite is its
  own decision, with its own review of the noise it brings.
- Pull requests are analyzed **unfiltered**; the `push: main` trigger is
  path-filtered to `app/**`, `web/**`, `scripts/**`,
  `.github/workflows/**`, `.github/actions/**`, excluding
  `app/generated/**`, `web/lib/api/**`, `web/dist/**`, `assets/**`, and the
  weekly sweep re-analyzes the whole tree with no filter. The PR trigger used
  to be filtered too, and Scorecard's SAST check counts a merged PR's commits
  as checked only when its head carries a completed CodeQL run — a PR
  confined to `docker-compose.dev.yml` got no run at all and held the score
  at 9 (alert #10) while it sat in the rolling window. A push re-analyzes the
  merge tree whose PR just ran the analysis, so the filter costs nothing
  there; a public repository pays nothing for the extra PR runs either.
- **Fork caveat:** advanced setup cannot upload SARIF for `pull_request`
  events from forks (`security-events: write` is not granted there); pushes
  and same-repo PRs are unaffected. Default setup handled forks. Revisit
  trigger: external contributors become regular — then revert to default
  setup.
- Migration order was binding: GitHub rejects advanced setup while default
  setup is configured, so default setup was disabled before `codeql.yml`
  merged. If this workflow ever leaves, disable advanced setup *before*
  re-enabling default setup, in that order.

## Scorecard

`scorecard.yml`, advisory. Runs the OSSF Scorecard over the repository
itself and publishes the result (`publish_results: true` — the repository
is public, which is what makes the score and its badge valid); the same
SARIF lands in the Security tab. Weekly plus every `main` push, so
ruleset changes (for which GitHub offers no event) are graded without a
long wait.

Known blind spot: the `branch_protection_rule` trigger covers **classic
protection rules only**. `main` is protected by a ruleset, and rulesets
have no event — so a ruleset edit re-grades at the next push or weekly run,
not on the edit itself. The trigger stays as the listener for classic
protection settings; do not read its absence on a ruleset edit as silence
meaning anything. Re-open the finding when GitHub adds a ruleset event, or
when `main` moves back to classic protection.

## Fuzzing

`fuzz.yml`, advisory, weekly. Runs `scripts/fuzz_archive.py` — an Atheris
target over the interchange parser, the one reader here that takes untrusted
bytes (an imported archive) — for ten bounded minutes with the seeds in
`fuzz/corpus/`. Two contracts from `format.py`'s docstring are asserted: a
malformed file is refused as `ArchiveError` and nothing else, and parsing the
files `serialize_archive` wrote re-exports them byte-identically. The first
run found both a body's leading blank line being eaten on re-import and a
`ValueError` escaping PyYAML's timestamp constructor as a 500; each has a
regression test in `app/kernel/tests/test_interchange_format.py`.

`just fuzz [seconds]` is the same target locally. A finding fails the run and
uploads the reproducer as the `fuzz-crash` artifact; a green run means those
seconds of mutation found nothing, not that the parser is proven. The seed
corpus is checked in, so a fix that regresses a known shape is re-found.

## The nightly and its audit

- `gate` first asks the only schedule question: did `main` move since the
  last successful nightly (it compares the last successful
  `event=schedule` run's `head_sha`)? Unchanged → everything below skips,
  no runner minutes. Manual dispatch always proceeds — whoever ran it
  asked for a sweep. It also resolves the full suite list from
  `scripts/affected.py --all --json`; the matrix is derived, never static.
- `audit` is the lockfile sweep: `uv export --locked` writes every locked
  requirement, runtime and dev, judged directly by `uvx pip-audit==2.10.1
  --strict`; `pnpm audit --audit-level high` checks the JavaScript side, dev
  dependencies included. Both lockfiles are read — the root workspace's
  `pnpm-lock.yaml` by the root step, and the standalone renderer's
  `video/pnpm-lock.yaml` by `pnpm --dir video audit --audit-level high`, which
  the root audit cannot reach. It **reddens the nightly but blocks no PR**: a
  CVE published against an existing dependency has no PR to ride in on, which
  is exactly why the sweep exists. The package name in the report says which
  side a finding is on. A PR's change is judged earlier by `dependency-review`
  (high severity + the AGPL/GPL deny list).
- `nightly-result` keeps **one** open issue labeled `ci/nightly`: opened
  on the first failure, a comment per further failure, closed the morning
  a nightly goes green. Scheduled runs only — a manual dispatch reports
  to nobody but its own log.

## Dependabot

| Ecosystem | Schedule | Groups | Cooldown | Notes |
| --- | --- | --- | --- | --- |
| `uv` | monthly | minor/patch, major | `default-days: 7`, majors 30 | `uv`, never `pip` — the pip updater cannot touch `uv.lock`; `fastapi`, `openai`, `python-multipart` and `ruff` land individually instead of in minor/patch, each rewrites a pinned surface (see the comment in `dependabot.yml`) |
| `npm` | monthly | minor/patch, major | `default-days: 7`, majors 30 | entry at `/`, not `/web`, so `pnpm-lock.yaml` moves with the manifest |
| `npm` (`/video`) | monthly | minor/patch, major | `default-days: 7`, majors 30 | the standalone Remotion renderer's own lockfile; `video/` is outside the root workspace, so a `/` entry never sees it |
| `docker` | monthly | — | none — the docker ecosystem rejects `cooldown` | reads the `FROM` pins in the `Dockerfile` |
| `github-actions` | weekly | minor/patch, major | `default-days: 3` — the Actions updater supports `default-days` only, so there is no 14-day major hold | two entries — workflows (`/`) and the composite tree (`/.github/actions/*`); weekly is what keeps the SHA pins current |

- The file carries `uv`, two `npm` entries (the root workspace at `/` and the
  standalone renderer at `/video`), `docker` and two `github-actions` entries. No
  `devcontainers` entry: it returns with a dev container, and this repository
  has none. Empty entries against absent trees were part of the defect this
  platform fixed.
- `docker` has **no cooldown**: the docker ecosystem documents no
  `semver-major-days`, and one unsupported key makes Dependabot discard the whole
  file, which stops every updater. Its base image pins are digest-pinned, so a
  bump is rare.
- The `web` stage's Node major follows `.nvmrc`, a test holds it, and
  Dependabot's allowed move is inside the major; a cross-major pull request
  stays red until `.nvmrc` moves with it.
- `rebase-strategy` is the default (`auto`); the old `disabled` let PRs rot
  behind strict status checks.
- Every update commits as `chore(<scope>)` — Dependabot's default
  `build(deps)` is not a conventional-commit type this repository allows.
- Security advisories fire immediately, independent of the schedule and
  cooldowns. Limit `5` open PRs per ecosystem. The cost win against the old
  setup comes from grouping (one PR per group, not per bump), not from
  testing less — dependency paths stay `SHARED` in `affected.py` and owe
  every suite.
- The pins Dependabot cannot follow are not left to memory: `pins.yml`
  checks them monthly and keeps one open `ci/tool-pins` issue while any is
  behind (see pin hygiene above).

# Tag-driven container release

> **PR #1084 union override (2026-11-30):** Tag-driven publication supersedes
> the old `release: published` / PR-digest handoff only. The Stage-2
> approval-triggered `container*` gates and `video-check` remain in `ci.yml` as
> independent pre-merge checks; `publish.yml` never consumes their candidate.

## Intent

A release must never become public before its container image has been built,
tested, promoted and signed. The release tag is the only source of the released
bytes; pull-request approval is only the human merge gate.

## Goals

- Build the release image from the tag, once.
- Keep the GitHub Release as a draft until every container gate and the final
  promotion succeed.
- Publish `:<version>`, `:<major.minor>` and `:latest` from one tested digest,
  moving `:<major.minor>` and `:latest` only forward.
- Leave ordinary pull-request CI and its single required `ci-required` check
  unchanged.
- Retire the PR-digest release handoff, not the independent Stage-2 pre-merge gates.

## Non-goals

- No new required status check or ruleset change.
- No admin-bypass removal; the owner escape hatch stays.
- No retroactive image build for old releases.
- No reusable container workflow: the four gates have one caller.

## Constraints

- Actions stay pinned by commit SHA with a release comment.
- Workflow changes owe the `settings` smoke suite.
- The release draft is published only by the final successful step.
- An older draft may publish its own version image and Release, but never moves
  `:<major.minor>`, `:latest` or GitHub's Latest designation backward.
- A missing previous image skips only the upgrade leg; registry outages fail.
- Broken GitHub Release entries are deleted only after the first green
  tag-driven publish, and their Git tags are retained.

## Approaches considered

1. **Draft + tag build (chosen).** release-please creates the tag immediately and
   leaves the Release as a draft. A `push: tags: ['v*']` workflow builds and gates
   the tag, promotes and signs the digest, then publishes the draft. This removes
   release publication's dependence on approval timing, PR-head mapping and
   same-name check supersession.
2. **Build on `release: published`.** Simple, but the release is already public
   when a build can fail.
3. **Build once in the release PR and promote later.** Preserves a single build,
   but needs a fragile cross-event artefact handoff. The failed v0.6.x releases
   showed that PR approval is not a reliable handoff boundary.

## Flow

1. A human approves and merges the release-please PR.
2. release-please writes the tag and a draft Release. The App token makes the tag
   push trigger workflows.
3. `resolve` checks out the tag, waits boundedly for the draft Release, and
   resolves version, commit, image and candidate tag from the tag itself.
4. `container` builds `narrare:candidate` with `REVISION=<tag commit>`, enforces
   the 450 MB ceiling, runs the shared smoke action, and pushes
   `ghcr.io/<repo>:sha-<tag commit>`.
5. `container-e2e`, `container-upgrade` and `container-external` pull that exact
   candidate. Upgrade walks published releases newest-first and uses the first
   one whose version image exists.
6. After all four gates succeed, `publish` reads the package's active GHCR
   version tags and decides which shared tags this release may move:
   `:<major.minor>` only when the candidate is at least the newest active version
   in its own line, `:latest` only when it is at least the newest active version
   overall. It promotes `:<version>` first, directly from the tested candidate,
   then copies the allowed shared tags from that version tag in a second call,
   signs the digest, appends it to the draft notes, and sets GitHub's Latest
   designation to the same verdict before publishing the draft last. Because
   shared tags copy `:<version>`, any shared-tag move implies the strict version
   marker already exists.
7. Any earlier failure leaves the Release as a draft. The failure path may append
   a warning to the draft, but never publishes it.

The active package tags are the honest record of what was promoted, unlike the
published Releases: a newer draft can have moved `:<major.minor>` and `:latest`
and then failed before its Release page went public, and that promotion must
still block an older draft. A newer draft whose promotion never ran leaves no
version tag behind and must not block. An older draft that finishes after a
newer released version therefore still publishes its own version image and its
Release page, but never moves `:<major.minor>`, `:latest` or the Latest
designation backward. The read and the tag moves share one job-level concurrency
group with `cancel-in-progress: false`, so two releases cannot interleave them.
GitHub keeps one running and one queued job per group, so a third publish that
arrives while one is running and one is waiting can displace the queued one. The
displaced Release stays a draft and can be dispatched again; displacement can
never move a shared tag backward.

The package endpoint follows the repository owner type: an organization lists
its container versions with the documented `per_page`/`state=active` query,
while the user-owned endpoint takes no query parameters and lists public
packages only. A private user-owned package makes that request fail, and the
publish job then fails closed before promotion.

## CI union after PR #1084

`ci.yml` keeps `pull_request`, `push: main`, `workflow_dispatch`, release-PR
classification and `version-bump`. Under the PR #1084 union it also keeps the
`pull_request_review` trigger, `video-check`, the four `container*` jobs, their
results in `ci-required`, and review-mode verdicts as independent pre-merge
checks. `publish.yml` alone owns the released image and never consumes the
PR-head candidate. `ci-required` remains the ruleset's only required context.

## Proof and cleanup

Static tests parse the release config and workflows and execute the small shell
verdicts where useful. Workflow lint, `just check`, the new unit tests and the
`settings` E2E file prove the change.

The first real v0.6.2 tag run is the live proof. Do not delete anything until
every observation below is made on that run.

**While the run is in progress** — from the `resolve` job log, before the final
publish step:

1. **Tag and draft exist, and the tag identity is right.** `gh release view
   v0.6.2 --json isDraft,tagName` answers `true` and `v0.6.2`. A successful run
   ends with `isDraft: false`, so this observation belongs to the window before
   the final publish step. `git rev-parse "v0.6.2^{commit}"` prints the release
   commit, and the `resolve` log line `resolved …:sha-<commit> for v0.6.2`
   names that same commit.

**After the run:**

2. **All four gates passed in the tag run.** `container` (build, 450 MB
   ceiling, smoke), `container-e2e` (the `chat` suite), `container-upgrade` and
   `container-external` are green in the `publish.yml` run for `v0.6.2`. The
   upgrade leg chose **v0.3.1** as the previous image — the newest published
   release whose version image exists — and ended `upgraded: chapter intact`.
3. **The promoted public tags name one digest.** v0.6.2 is newer than every
   active version tag the package carries, so `:<version>`, `:0.6` and `:latest`
   all moved.
   `docker buildx imagetools inspect ghcr.io/<owner>/narrare:0.6.2`, `:0.6` and
   `:latest` print the same `Manifest.Digest`; that digest is also the one
   recorded in the release notes. The `Choose the shared tags this release may
   move` step printed `promote_minor=true` and `promote_latest=true`.
4. **The Release was published last.** `gh release view v0.6.2 --json
   isDraft,isLatest` answers `false` and `true`, and the final `publish` step is
   the one that ran `gh release edit --draft=false --latest=true`. A failed gate
   ends the run before promotion, so that run does not move any public tag (its
   internal `:sha-<commit>` candidate may already exist). A failed promotion may
   already have moved some of the public tags: read the warning appended to the
   draft and inspect every tag before retrying.

Only after those four observations, delete the broken GitHub Release entries.
This is a manual follow-up, never part of the workflow:

```bash
gh release delete v0.3.0
gh release delete v0.4.0
gh release delete v0.5.0
gh release delete v0.6.0
gh release delete v0.6.1
```

No command carries `--cleanup-tag`: the Git tags are history and must remain.
Verify it:

```bash
for tag in v0.3.0 v0.4.0 v0.5.0 v0.6.0 v0.6.1; do
  git ls-remote --exit-code --tags origin "refs/tags/$tag" >/dev/null || exit 1
done
gh release view v0.6.2 --json isDraft,isLatest
```

All five tags still resolve, and v0.6.2 is the latest release and not a draft.
If a tag is missing, stop: the delete command was wrong, and the tag must be
restored before anything else.

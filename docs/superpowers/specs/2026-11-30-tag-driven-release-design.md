# Tag-driven container release

## Intent

A release must never become public before its container image has been built,
tested, promoted and signed. The release tag is the only source of the released
bytes; pull-request approval is only the human merge gate.

## Goals

- Build the release image from the tag, once.
- Keep the GitHub Release as a draft until every container gate and the final
  promotion succeed.
- Publish `:<version>`, `:<major.minor>` and `:latest` from one tested digest.
- Leave ordinary pull-request CI and its single required `ci-required` check
  unchanged.
- Remove the approval-triggered `:sha-<PR-head>` artefact path.

## Non-goals

- No new required status check or ruleset change.
- No admin-bypass removal; the owner escape hatch stays.
- No retroactive image build for old releases.
- No reusable container workflow: the four gates have one caller.

## Constraints

- Actions stay pinned by commit SHA with a release comment.
- Workflow changes owe the `settings` smoke suite.
- The release draft is published only by the final successful step.
- A missing previous image skips only the upgrade leg; registry outages fail.
- Broken GitHub Release entries are deleted only after the first green
  tag-driven publish, and their Git tags are retained.

## Approaches considered

1. **Draft + tag build (chosen).** release-please creates the tag immediately and
   leaves the Release as a draft. A `push: tags: ['v*']` workflow builds and gates
   the tag, promotes and signs the digest, then publishes the draft. This removes
   approval timing, PR-head mapping and same-name check supersession.
2. **Build on `release: published`.** Simple, but the release is already public
   when a build can fail.
3. **Build once in the release PR and promote later.** Preserves a single build,
   but needs a fragile cross-event artefact handoff. The failed v0.6.x releases
   showed that PR approval is not a reliable handoff boundary.

## Flow

1. A human approves and merges the release-please PR.
2. release-please writes the tag and a draft Release. The App token makes the tag
   push trigger workflows.
3. `publish.yml` checks out the tag, waits briefly for the draft, and resolves
   version, commit, image and candidate tag from the tag itself.
4. `container` builds `narrare:candidate` with `REVISION=<tag commit>`, enforces
   the 450 MB ceiling, runs the shared smoke action, and pushes
   `ghcr.io/<repo>:sha-<tag commit>`.
5. `container-e2e`, `container-upgrade` and `container-external` pull that exact
   candidate. Upgrade walks published releases newest-first and uses the first
   one whose version image exists.
6. After all four gates succeed, `publish` promotes the candidate to the version,
   minor-line and `latest` tags, signs the digest, appends the digest to the draft
   notes, and runs `gh release edit "$TAG" --draft=false --latest` last.
7. Any earlier failure leaves the Release as a draft. The failure path may append
   a warning to the draft, but never publishes it.

## CI retirement

`ci.yml` keeps `pull_request`, `push: main`, `workflow_dispatch`, release-PR
classification and `version-bump`. It loses the `pull_request_review` trigger,
the four `container*` jobs, their results in `ci-required`, and review-mode
verdicts. `ci-required` remains the ruleset's only required context.

## Proof and cleanup

Static tests parse the release config and workflows and execute the small shell
verdicts where useful. Workflow lint, `just check`, the new unit tests and the
`settings` E2E file prove the change. The first real v0.6.2 tag run is the live
proof: draft exists, four gates pass, upgrade uses v0.3.1, all public tags share
one digest, and only then is the Release published.

After that green publish, delete the GitHub Release entries for v0.3.0, v0.4.0,
v0.5.0, v0.6.0 and v0.6.1 with `gh release delete` without `--cleanup-tag`.
Verify every tag still resolves and v0.6.2 is latest.

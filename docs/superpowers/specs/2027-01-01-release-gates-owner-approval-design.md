# Release Gates: Owner-Only Approval and Non-Cancelling Comment Runs — Design

**Date:** 2027-01-01 · **Status:** agreed with the owner in conversation · **Lane:** bounded tooling change (no product surface)

## Intent and why

`release-gates.yml` opens the artefact gates of the release PR — the `container` job with
`packages: write` that pushes a `:sha-<commit>` candidate to GHCR, and `container-gates` —
when a review with state `approved` names the current head. The repository is public; by
default any GitHub user can submit an approving review, and the repository setting *Code
review limits* was off on 2027-01-01 (owner confirmed). A stranger's approval would run the
build and turn the required check `release-gates-required` green. It does not let them merge,
and `publish.yml` builds the tagged commit independently — but "a responsible human
approved" would be bypassed and an unapproved candidate would land in the registry.

Separately, every review submission starts a Release Gates run on the same head. Comment
reviews share one concurrency group with `cancel-in-progress: true`, so a burst of comment
reviews (three in three seconds on PR #1706, #1681 and #1697) cancels a running comment run
whose `if: always()` aggregator then reports `failure` from `changes=cancelled` — a red
required check on the very head it could no longer judge. Measured on 2027-01-01: 13 of 14
cancelled CI and Release Gates runs ended with such an aggregator. The red did not block in
the observed cases (GitHub evaluates the newest check suite per workflow; PR #1681 auto-merged
with the stale red present, and in #1706 the last gate was `ci-required` behind `sonar`),
but it misleads agents into reruns and blocks whenever the cancelled run is the newest suite.

Two smaller defects live in the same verdict: the aggregator's final review re-read takes each
reviewer's latest non-pending review, so an approver's later `COMMENTED` review hides their
approval; and a dismissed approval fires no run (`types: [submitted]`), so a withdrawn
approval leaves the gate green.

## Goals

1. Only the repository owner's approval opens the artefact gates and satisfies the verdict.
2. Comment reviews no longer cancel each other; the ghost red from superseded comment runs
   disappears.
3. A withdrawn approval turns the gate red again.
4. An approver's later comment does not invalidate their approval in the run that judges it.
5. The `always()` invariant stays: a skipped, cancelled or failed gate never goes green, and
   nothing abstains.

## Non-goals

- Aggregators of superseded `pull_request` runs (old SHA) keep reporting red — harmless, the
  price of the invariant.
- A cancelled approved run on the release PR stays red — the safe side.
- A manual cancellation still produces a red aggregator; a rerun or a new review resolves it.
- A comment review after the approval still starts a newer, red run on the release PR
  (`REVIEW_STATE != approved`): the approval is the last review the release PR receives.
  Documented, not changed.
- No change to `ci.yml`, the ruleset, `publish.yml` or the `release-pr` composite.

## Anti-goals

- A "no-op green" from a review run that could override a real red or a running
  `pull_request` run on the same head.
- A job skipped by condition standing in for a verdict (GitHub counts a skipped required
  check as success).
- Restructuring the job graph.

## Constraints

- One collaborator today: the owner (`jmerifjKriwe`, admin). `author_association == "OWNER"`
  is the precise authorization and needs no permission API. Extending it to a second
  maintainer means checking `repos/{repo}/collaborators/{user}/permission` (whether
  `GITHUB_TOKEN` may call it is untested) — a workflow comment, not code.
- No workflow check can tell an agent holding the owner's token from the owner. `AGENTS.md`
  states the rule: an agent submits comments, never an approving review.
- *Code review limits* is defense in depth and the owner's action in the repository settings;
  the gate does not depend on it.
- `app/kernel/tests/test_release_pipeline.py` pins the workflow: `types == ["submitted"]`
  (line 167), `cancel-in-progress == "true"` (line 597), the cancelled matrix (line 557).

## Approaches

1. **Aggregator guard — rejected.** Keep the cancellation; let the aggregator publish green for
   a superseded comment run on an ordinary PR when a `release-gates-required=success` already
   exists on the head. It publishes green from a cancelled run, adds API reads and a
   permission, and has more moving parts than the collision it removes.
2. **Skip `changes` on ordinary review events and report N/A green — rejected.** A review
   run's green could override a real red or a still-running `pull_request` run on the same
   head, and a skipped job counts as success.
3. **Concurrency expression — chosen.** `cancel-in-progress` only for `pull_request` runs and owner approvals.
   GitHub keeps one running and one pending run per group and discards an older pending run
   without starting a job (observed: run 53155138806, cancelled, zero jobs). This removes the
   same-head collision at its source and leaves `always()` and "cancelled is red" untouched.

Owner authorization, the comment filter and the `dismissed` trigger are verdict corrections
in the same file; a finding on the feature being changed is fixed in the same change.

## Decisions

- Trigger: `types: [submitted, dismissed]`.
- Concurrency: `cancel-in-progress: ${{ github.event_name != 'pull_request_review' ||
  (github.event.review.state == 'approved' && github.event.review.author_association == 'OWNER') }}`;
  the group expression also requires `github.event.review.author_association == 'OWNER'`
  for the `-approved` group. The `-approved` group holds only owner approvals; an approval
  from any other author is handled like a comment (review finding on PR #1708).
- `changes` approval step: new env `REVIEW_ASSOCIATION: ${{ github.event.review.author_association }}`.
  `approved=true` only when the state is approved, the review commit equals the current head
  and the association is `OWNER`; otherwise an `::error` names the association.
- Aggregator jq: consider only `APPROVED`, `CHANGES_REQUESTED` and `DISMISSED`; per reviewer
  the latest of those; valid only when it is `APPROVED` with
  `author_association == "OWNER"` and `commit_id == head`. Error copy: "no valid
  non-dismissed owner approval of the current head".
- A `dismissed` review turns the release PR red even when another valid approval exists —
  deliberate, the safe side; a fresh approval reopens the gates.
- Docs: `docs/architecture/github.md` (workflow map row, aggregator paragraph, a note on the
  repository setting) and one paragraph in the `Git` section of `AGENTS.md`.

## Left to the builder

- The exact wording of the two new notices and of the expanded comments.
- The output format of the live-proof commands.

## Evidence (2027-01-01)

- PR #1706: red aggregator 14:57:22 (run 53155136148, attempt 1), green sibling 14:57:45;
  `ci-required` green 15:03:37, auto-merge 15:03:40.
- PR #1681: red run 53136786358 never rerun; the PR auto-merged 12:20:33 (auto-merge does not
  apply bypass actors).
- Release Gates, last 200 runs (about 19 hours): 38 review runs, all on ordinary PRs, 5
  cancelled; 6 cancelled `pull_request` runs; every run whose aggregator completed ended in
  `failure`.
# Release Gates: Owner-Only Approval and Non-Cancelling Comment Runs — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Only the repository owner's approval opens the release PR's artefact gates, and comment reviews no longer cancel each other into a red `release-gates-required`.

**Architecture:** Four small edits in `.github/workflows/release-gates.yml` (trigger types, concurrency expression, owner binding in the `changes` approval step, aggregator jq), pinned by `app/kernel/tests/test_release_pipeline.py`; a paragraph each in `docs/architecture/github.md` and `AGENTS.md`. No job-graph change: `if: always()` and "cancelled is red" stay.

**Tech Stack:** GitHub Actions workflow YAML, bash and jq inside workflow steps, pytest with the existing subprocess harness (`_gh_step`), `gh` CLI for the live proof.

**Spec:** `docs/superpowers/specs/2027-01-01-release-gates-owner-approval-design.md` (Task 0 moves it there from `~/.opencode/plan/`).

## Global Constraints

- The repository is public and has one collaborator, the owner. Authorization literal: `author_association == "OWNER"` — nothing broader.
- Trigger: `types: [submitted, dismissed]`.
- Concurrency: `cancel-in-progress: ${{ github.event_name != 'pull_request_review' || github.event.review.state == 'approved' }}`; the `group` expression is unchanged.
- `release-gates-required` keeps `if: always()`; the aggregator's `CHANGES != success` red rule stays; a skipped, cancelled or failed gate never goes green.
- No change to `ci.yml`, the ruleset, `publish.yml` or `.github/actions/release-pr`.
- Commit types are hidden: `ci(release-gates)`, `chore(docs)`, `chore(plan)`; no `User-visible:` line. Every agent commit ends with `Assisted-by: OpenCode (<model>)`, added with `git commit --trailer`. No `--no-verify`, no force push.
- Lane: bounded change. One implementer (`opencode-go/deepseek-v4.1-flash`, fallback `opencode/deepseek-v4.1-flash-free`) for every task; one independent review of the whole diff (`opencode-go/deepseek-v4.1-flash`, same fallback) before anything is committed. No issue: the findings belong to the feature being changed.
- Checks: `just test-file app/kernel/tests/test_release_pipeline.py` and `just lint` (both inner loop, not slot-gated). actionlint and zizmor run in the PR's `workflow-lint` job.

## Review Focus

1. A stranger's or a bot's approval (`NONE`, `CONTRIBUTOR`) must not open the gates — Task 1, cases `non-owner` and `non-owner-approval`.
2. A review payload without `author_association` must not count as an owner approval — Task 1, case `review-without-association`.
3. The association check must sit after the event and state check, so a `pull_request` run with an empty review object is unaffected — Task 1, static order assertion.
4. A `dismissed` review on an ordinary PR owes nothing and stays green — Task 1, case `dismissed-ordinary`.
5. Three comment reviews in a burst must leave no failed aggregator on the head — Task 5, live proof (concurrency cannot be expressed in the unit harness).

---

### Task 0: Move design and plan into the repository

**Files:**
- Create: `docs/superpowers/specs/2027-01-01-release-gates-owner-approval-design.md`
- Create: `docs/superpowers/plans/2027-01-01-release-gates-owner-approval-plan.md`
- Delete (move): both files under `~/.opencode/plan/`

- [ ] **Step 1: Create an isolated worktree on a new branch**

Use the superpowers:using-git-worktrees skill to create a worktree off `narrare/main` (fetch first) on branch `ci/release-gates-owner-approval`. The main checkout is shared with other sessions and stays untouched.
Expected: `git -C <worktree> status -sb` shows `## ci/release-gates-owner-approval` with nothing to commit.

- [ ] **Step 2: Move both documents**

Run: `mv ~/.opencode/plan/2027-01-01-release-gates-owner-approval-design.md <worktree>/docs/superpowers/specs/` and `mv ~/.opencode/plan/2027-01-01-release-gates-owner-approval-plan.md <worktree>/docs/superpowers/plans/`
Expected: `git status --short` lists two untracked files under `docs/`; `ls ~/.opencode/plan | grep release-gates` prints nothing. Move, never copy.

- [ ] **Step 3: Commit later, with the others (Task 5)** — subject `chore(plan): release gates owner approval design and plan`.

### Task 1: Owner-only approval, comment filter, dismissed trigger

**Files:**
- Modify: `.github/workflows/release-gates.yml:12-17` (trigger), `:67-92` (approval step), `:240-244` (aggregator comment), `:339-346` (jq and error copy)
- Modify: `app/kernel/tests/test_release_pipeline.py:167`, `:180-182`, `:374-375`, `:424-446`, `:486-560`
- Modify: `docs/architecture/github.md:15`, `:201-206`

**Interfaces:**
- Produces: test helpers `_review(login, state, commit=HEAD_SHA, ident=1, association="OWNER")` and `_run_approval(tmp_path, *, state="approved", commit=HEAD_SHA, head=HEAD_SHA, status=0, association="OWNER")`; the workflow outputs `steps.approval.outputs.approved` and `.head_sha` keep their names.

- [ ] **Step 1: Write the failing tests**

In `test_ci_and_release_gates_split_the_stage2_approval_gates` replace line 167 with:

```python
    assert release["on"]["pull_request_review"]["types"] == ["submitted", "dismissed"]
```

and add after the `changes_job["outputs"]["head_sha"]` assertion (line 182):

```python
    approval_step = _step(changes_job, "Bind the approval to the current head")
    assert approval_step["env"]["REVIEW_ASSOCIATION"] == "${{ github.event.review.author_association }}"
    run = str(approval_step["run"])
    assert run.index('[ "$REVIEW_STATE" != approved ]') < run.index('[ "$REVIEW_ASSOCIATION" != OWNER ]')
```

Replace `_review` (line 374) with:

```python
def _review(
    login: str,
    state: str,
    commit: str = HEAD_SHA,
    ident: int = 1,
    association: str = "OWNER",
) -> dict[str, Any]:
    return {
        "user": {"login": login},
        "state": state,
        "commit_id": commit,
        "id": ident,
        "author_association": association,
    }
```

In `_run_approval` add the keyword `association: str = "OWNER"` and `"REVIEW_ASSOCIATION": association` to its `extra` dict.

In `test_approval_binds_the_review_commit_to_the_current_head` extend `cases` with:

```python
        ("dismissed", {"state": "dismissed"}, "false", ""),
        ("non-owner", {"association": "CONTRIBUTOR"}, "false", ""),
```

In `test_release_gates_aggregator_judges_the_current_head` add after the `positive` assertion:

```python
    after_comment = _run_aggregator(
        tmp_path / "comment-after-approval",
        REVIEWS=[_review("alice", "APPROVED"), _review("alice", "COMMENTED", ident=2)],
    )
    assert after_comment.returncode == 0, after_comment.stdout + after_comment.stderr
    dismissed_ordinary = _run_aggregator(
        tmp_path / "dismissed-ordinary",
        RELEASE_PR="false",
        EVENT="pull_request_review",
        REVIEW_STATE="dismissed",
        APPROVED="",
        APPROVED_HEAD="",
        CONTAINER="skipped",
        CONTAINER_GATES="skipped",
    )
    assert dismissed_ordinary.returncode == 0, dismissed_ordinary.stdout + dismissed_ordinary.stderr
```

and extend `red_cases` with:

```python
        (
            "non-owner-approval",
            {"REVIEWS": [_review("stranger", "APPROVED", association="NONE")]},
        ),
        (
            "review-without-association",
            {"REVIEWS": [{"user": {"login": "alice"}, "state": "APPROVED", "commit_id": HEAD_SHA, "id": 1}]},
        ),
        (
            "dismissed-despite-another-approval",
            {
                "REVIEW_STATE": "dismissed",
                "APPROVED": "false",
                "APPROVED_HEAD": "",
                "CONTAINER": "skipped",
                "CONTAINER_GATES": "skipped",
            },
        ),
```

- [ ] **Step 2: Run the tests and watch the new ones fail**

Run: `just test-file app/kernel/tests/test_release_pipeline.py`
Expected: FAIL on the trigger assertion (`['submitted'] != ['submitted', 'dismissed']`), on `comment-after-approval` and on `non-owner-approval`; `dismissed-ordinary` and `dismissed-despite-another-approval` already pass (they pin today's behaviour).

- [ ] **Step 3: Implement the workflow edits**

Trigger (lines 14-17):

```yaml
  # The artefact gates run when a human approves the release pull request, not
  # when release-please rewrites it — which happens after every merge to main.
  # A dismissal is judged too: a withdrawn approval must not leave a green gate.
  pull_request_review:
    types: [submitted, dismissed]
```

Approval step: add `REVIEW_ASSOCIATION: ${{ github.event.review.author_association }}` to the `env` block, and replace the `else` that follows the `::notice::no approval of a current commit` line with this branch followed by `else`:

```bash
          elif [ "$REVIEW_ASSOCIATION" != OWNER ]; then
            echo "::error::review approved by a '${REVIEW_ASSOCIATION:-unknown}' author; only the repository owner's approval runs the artefact gates (a public repository takes approvals from anyone until its code review limits are on)"
          else
```

Aggregator comment (lines 240-244): change the second sentence to "a release PR only with a valid non-dismissed owner approval of the current head" and add: "Only `author_association == OWNER` counts — a public repository takes approvals from anyone by default. A reviewer's later `COMMENTED` review does not replace their verdict; only `CHANGES_REQUESTED` or `DISMISSED` does."

Aggregator jq (lines 339-341) and error copy (line 346):

```bash
                if ! valid=$(printf '%s' "$reviews" | jq -rs --arg head "$head" '
                  flatten
                  | map(select(.state == "APPROVED" or .state == "CHANGES_REQUESTED" or .state == "DISMISSED"))
                  | group_by(.user.login // ("id:" + (.id | tostring)))
                  | map(max_by(.id // 0))
                  | any(.state == "APPROVED" and .author_association == "OWNER" and .commit_id == $head)
                '); then
                  valid=""
                fi
                if [ "$valid" != true ]; then
                  echo "::error::no valid non-dismissed owner approval of the current head $head"
```

- [ ] **Step 4: Run the tests and lint**

Run: `just test-file app/kernel/tests/test_release_pipeline.py`, then `just lint`
Expected: all tests pass; lint clean.

- [ ] **Step 5: Document the verdict**

`docs/architecture/github.md` line 15: the trigger cell becomes `pull_request_review: [submitted, dismissed]`.
Lines 201-206: after "(approval and all four `container*` gates must pass)" insert: "The approval counts only from the repository owner (`author_association == OWNER`); the repository is public and takes approving reviews from anyone until *Settings → Moderation options → Code review limits* is on, which is defense in depth the gate does not depend on. A `dismissed` review starts a run and turns the release PR red until a fresh approval. An approver's later `COMMENTED` review does not replace their verdict, but it still starts a newer, red run on the release PR — the approval is the last review a release PR receives."

- [ ] **Step 6: Commit in Task 5** — subject `ci(release-gates): open the artefact gates only for the owner's approval`.

### Task 2: Comment reviews no longer cancel each other

**Files:**
- Modify: `.github/workflows/release-gates.yml:19-24`
- Modify: `app/kernel/tests/test_release_pipeline.py:586-597`
- Modify: `docs/architecture/github.md:201-206` (same paragraph as Task 1)

- [ ] **Step 1: Write the failing test**

In `test_release_gates_checks_out_the_approved_head_and_keeps_comments_apart` replace the comment (lines 592-593) and line 597 with:

```python
    # Concurrency is a static assertion on the grouping expression: an approval
    # run and a comment run never share a group, while two approvals do. Only a
    # push or a newer approval cancels: the `always()` aggregator of a cancelled
    # comment run reports red on the very head it can no longer judge.
    group = str(workflow["concurrency"]["group"])
    assert "-approved" in group and "'-review'" in group
    assert "github.event.review.state == 'approved'" in group
    assert workflow["concurrency"]["cancel-in-progress"] == (
        "${{ github.event_name != 'pull_request_review' || github.event.review.state == 'approved' }}"
    )
```

- [ ] **Step 2: Run the test and watch it fail**

Run: `just test-file app/kernel/tests/test_release_pipeline.py`
Expected: FAIL with `'true' != "${{ github.event_name != ... }}"`.

- [ ] **Step 3: Implement the concurrency expression**

```yaml
concurrency:
  # Review groups keep a pull request run, a comment review and an approved
  # review apart: a comment must not cancel a running approved build, while a
  # new approval supersedes an older approved run in its own group. Only a push
  # or a newer approval cancels: the `always()` aggregator of a cancelled run
  # still reports, and a cancelled comment run left a red
  # `release-gates-required` on the very head it could no longer judge (PR
  # #1706, #1681 and #1697 on 2027-01-01). Comment runs queue instead — one
  # running, one pending, any further pending run is discarded jobless.
  group: release-gates-${{ github.ref }}${{ github.event_name == 'pull_request_review' && (github.event.review.state == 'approved' && '-approved' || '-review') || '' }}
  cancel-in-progress: ${{ github.event_name != 'pull_request_review' || github.event.review.state == 'approved' }}
```

- [ ] **Step 4: Run the tests and lint**

Run: `just test-file app/kernel/tests/test_release_pipeline.py`, then `just lint`
Expected: all tests pass; lint clean.

- [ ] **Step 5: Document**

`docs/architecture/github.md`, same paragraph: append "Comment runs do not cancel each other — `cancel-in-progress` is off for reviews that are not approvals — because the `always()` aggregator of a cancelled run reports red on the head it can no longer judge; GitHub keeps one running and one pending comment run and discards any further pending one without a job."

- [ ] **Step 6: Commit in Task 5** — subject `ci(release-gates): stop cancelling comment review runs`.

### Task 3: The rule for agents

**Files:**
- Modify: `AGENTS.md:219-222` (`Git` section, after the *Demo films* paragraph)

- [ ] **Step 1: Append the paragraph**

```markdown
**Approvals are the owner's own act.** The release PR's artefact gates open only on an
`OWNER` approval of the current head (`release-gates.yml`); a public repository takes
approving reviews from anyone by default, and no workflow can tell an agent holding the
owner's token from the owner. An agent submits comments, never an approving review.
```

- [ ] **Step 2: Verify**

Run: `just test-docs`
Expected: passes; `grep -c "Approvals are the owner" AGENTS.md` prints `1`.

- [ ] **Step 3: Commit in Task 5** — subject `chore(docs): agents submit no approving review`.

### Task 4: Independent review of the whole diff

- [ ] **Step 1: Hand the diff to the reviewer**

Run: `git diff narrare/main --stat` and hand `git diff narrare/main` plus both documents to the reviewer (`opencode-go/deepseek-v4.1-flash`, fallback `opencode/deepseek-v4.1-flash-free`).
Expected: the reviewer confirms Tasks 0-3 against this plan, the literals in Global Constraints and the five Review Focus lines, and that `if: always()` and the `CHANGES != success` rule are untouched. Findings are fixed before Task 5.

### Task 5: Commits, push, pull request, live proof

- [ ] **Step 1: Commit in four steps, each with the trailer**

Subjects, in order: `chore(plan): release gates owner approval design and plan` · `ci(release-gates): open the artefact gates only for the owner's approval` · `ci(release-gates): stop cancelling comment review runs` · `chore(docs): agents submit no approving review`. Each with `git commit --trailer "Assisted-by: OpenCode (<model>)"`. The two `ci` bodies state the effect: "a stranger's approval can no longer run the artefact gates or turn the release gate green" and "a cancelled comment run can no longer leave a red release-gates-required on the head".

- [ ] **Step 2: Push and open the pull request**

Run: `git push -u narrare ci/release-gates-owner-approval`
Title (a plain sentence, not conventional): `Only the owner's approval opens the release gates, and comment reviews no longer cancel each other`. The body names the owner's follow-through — enable *Settings → Moderation options → Code review limits* — and references the design and plan paths under `docs/superpowers/`.

- [ ] **Step 3: Live proof — three comment reviews in a burst**

Run within a few seconds: `gh pr review <n> --comment --body "release-gates probe 1"`, then the same with `2` and `3`, then `gh run list --workflow "Release Gates" --branch ci/release-gates-owner-approval --limit 6 --json databaseId,event,status,conclusion`.
Expected: the three `pull_request_review` runs show no `failure`; exactly one is `cancelled` and `gh api "repos/jmerifjKriwe/narrare/actions/runs/<cancelled-id>/jobs?filter=all" --jq '.jobs | length'` prints `0`; `gh api "repos/jmerifjKriwe/narrare/commits/<head-sha>/check-runs?filter=all&per_page=100" --jq '.check_runs[] | select(.name=="release-gates-required") | .conclusion' | sort -u` prints only `success`.
If a failed aggregator appears, the PR's review events still ran the old workflow version: record it, merge, and repeat the probe on a scratch PR — the unit assertion remains the proof of the expression.

- [ ] **Step 4: Owner path**

No live proof is possible before the next release: the owner approval is exercised on the next release PR. The unit cases `non-owner-approval`, `review-without-association` and `comment-after-approval` are the proof; the next release approval must show a green `release-gates-required` from the `-approved` run.
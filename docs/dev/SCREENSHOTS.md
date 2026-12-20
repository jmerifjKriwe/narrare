# Updating screenshots

After [developer setup](QUICKSTART.md#run-it), run these commands from the repository root:

```bash
uv run playwright install chromium   # once per fresh setup
just screenshots
```

`just screenshots` boots the same stack the E2E suites use, loads the bundled
demo novel, captures every master frame listed in
`scripts/screenshot_manifest.py` into `assets/screenshots/`, and regenerates the
collection index at [docs/screenshots/README.md](../screenshots/README.md). Run
it when a surface a frame shows has changed: the asset tests pin the image paths,
captions and dimensions, but they cannot prove the pixels still show the current UI.
Two captures produce identical bytes here. Fonts are bundled under
`web/public/fonts` — the UI sans, the brand serif and IBM Plex Mono — and the ⌘
mark is an SVG, so a capture does not read the machine's font packages. Whether a
runner renders the same bytes is what the `Screenshots` workflow answers: it
regenerates the masters, and a run that changes no frame opens no PR.

## Automated captures

The same recipe runs as the `Screenshots` workflow. Every push to `main` starts
its short `decide` job, which skips capture unless a UI-relevant path changed
(`web/` or `app/capabilities/*/web/` — except the files under those prefixes
that cannot change a frame: test and spec files, the `web/lib/test/` helpers,
typecheck-only config and non-English catalogs — `i18n/en.json`,
`scripts/screenshots.py`, `scripts/capture_clock.py` or `scripts/screenshot_manifest.py`) or a commit
footer overrides the decision. The decide range widens to the last successful
run of this workflow when that commit is an ancestor of the pushed commit, so
a UI change in a push displaced by a newer queued push still triggers capture.
A change to a path a frame shows recaptures only that frame's shot or shots; a
shared or unmapped UI path recaptures every frame, and the index is always
complete.
Manual dispatch and the Sunday schedule (`0 6 * * 0`) always capture every
frame from `main`: a dispatch from a feature branch still checks out `main`,
so the update pull request proposes only frames and the index against
`main`, never feature-branch commits. A push instead captures the commit
that triggered it — the commit the decide job selected shots against — so a
newer `main` commit that renames or removes a shot cannot break that
selection; the run log notes the captured commit alongside the triggering
event, ref and commit. When a run changes a frame or the index it opens a
pull request; if a screenshot update pull request is already open, the run
stacks a normal commit carrying the newest captures onto that PR's branch
(fast-forward, never a force push) instead of opening a duplicate, so a
frame captured while the PR was pending is never discarded. The workflow is
advisory and never a required check. The footer `Screenshots: regenerate`
forces a run; `Screenshots: skip` suppresses one
unless a UI path changed too. Footers are read from the pushed commits, never
from a merge commit's generated body, so a pull request title cannot trigger a
capture. The workspace frames show the AI Assistant dock as not yet
available; that is the real UI and stays visible in the captures — never
crop it out to imply a feature the app does not have.

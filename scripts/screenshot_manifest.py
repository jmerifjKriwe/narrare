"""The canonical screenshot manifest and its overview renderer.

``SHOTS`` is the manifest for every master frame in ``assets/screenshots/``: its
stable name, title, caption, group and theme. The capture script writes the
PNGs from this list, and ``docs/screenshots/README.md`` is ``render_index``'s
output, so the collection and its index cannot drift apart.

``README_SHOTS`` is the curated subset the README embeds, in display order. It
is derived from the ``readme`` flag rather than maintained as a second list, so
the page and the collection cannot disagree about which frames it shows.

The ``01``-``19`` generation was audited against the live product before this
manifest became authoritative. Names whose surface and pixels survived kept
their place under a new number when the pixels changed; the dead surfaces
(the retired chat dock, the global knowledge page, the design gallery, the
structure view and the shortcuts page) are gone, and nothing was overwritten
under an old URL.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

_GROUP_ORDER: tuple[str, ...] = (
    "Writing",
    "Knowledge",
    "Planning",
    "Settings",
    "Assistant",
)
_NAME = re.compile(r"\d{2}-[a-z0-9-]+")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_MARKDOWN = re.compile(r"([\\`*_\[\]<>#])")
_LINK_ROOT = "../../assets/screenshots"


@dataclass(frozen=True)
class StandIn:
    """One surface whose frame shows a deterministic model stand-in.

    One list feeds both disclosures: the collection index cites frame numbers,
    the README cannot show them. A surface added here reaches both pages, so a
    new stand-in cannot be disclosed in one place and omitted from the other.
    """

    surface: str
    """The frame's name inside the sentence, e.g. ``dossiers``."""
    clause: str
    """What the frame shows, verb included."""
    frames: tuple[str, ...] = ()
    """The collection's frame numbers, cited in the index only."""
    both: bool = False
    """The surface appears in two frames, so the sentence says ``both``."""


STAND_INS: tuple[StandIn, ...] = (
    StandIn(
        "dossiers",
        "shows extraction output from the fake extraction provider",
    ),
    StandIn(
        "knowledge-dock",
        "shows a finding from the fake consistency provider and the extracted cast",
        frames=("36",),
    ),
    StandIn(
        "AI-rules",
        "shows the fake provider card",
        frames=("29",),
    ),
    StandIn(
        "interview",
        "show stand-in replies",
        frames=("33", "34"),
        both=True,
    ),
    StandIn(
        "graph",
        "show the extracted cast",
        frames=("39", "40"),
        both=True,
    ),
    StandIn(
        "continuation",
        "uses the chat stand-in",
    ),
)
"""Every surface whose frame reaches a model through the deterministic stand-in."""

_STAND_IN_LEAD = (
    "Some frames use deterministic stand-ins at the model boundary "
    "(the development fake, which now serves only under `NARRE_ALLOW_FAKE=1`): "
)


def render_stand_in_disclosure(stand_ins: Sequence[StandIn], *, frames: bool) -> str:
    """One sentence naming every stand-in surface, numbered for the index only."""
    clauses: list[str] = []
    for entry in stand_ins:
        subject = f"both {entry.surface} frames" if entry.both else f"the {entry.surface} frame"
        if frames and entry.frames:
            subject = f"{subject} ({' and '.join(entry.frames)})"
        clauses.append(f"{subject} {entry.clause}")
    if not clauses:
        raise ValueError("a stand-in disclosure needs at least one surface")
    body = ", ".join(clauses[:-1]) + f", and {clauses[-1]}"
    return f"{_STAND_IN_LEAD}{body}."


STAND_IN_DISCLOSURE = render_stand_in_disclosure(STAND_INS, frames=True)
README_STAND_IN_DISCLOSURE = render_stand_in_disclosure(STAND_INS, frames=False)


def _escape_markdown(text: str) -> str:
    """Keep authored Markdown punctuation literal in a heading or link label."""
    return _MARKDOWN.sub(lambda match: f"\\{match.group(0)}", text)


@dataclass(frozen=True)
class Shot:
    """One master frame and the words that describe it."""

    name: str
    title: str
    caption: str
    group: str
    theme: Literal["light", "dark"]
    readme: bool = False

    @property
    def filename(self) -> str:
        """The master file's name in ``assets/screenshots/``."""
        return f"{self.name}.png"


SHOTS: tuple[Shot, ...] = (
    Shot(
        "20-workspace-rebuilt",
        "The rebuilt writing workspace",
        "The scene-centric workspace with the explorer, editor and docks together",
        "Writing",
        "light",
        readme=True,
    ),
    Shot(
        "21-workspace-rebuilt-dark",
        "The rebuilt writing workspace in dark",
        "The same workspace in the reader's stored dark theme",
        "Writing",
        "dark",
        readme=True,
    ),
    Shot(
        "22-zen",
        "Zen mode",
        "The prose alone, with the explorer and docks out of the way",
        "Writing",
        "light",
        readme=True,
    ),
    Shot(
        "23-zen-dark",
        "Zen mode in dark",
        "The same uninterrupted prose in the reader's stored dark theme",
        "Writing",
        "dark",
    ),
    Shot(
        "24-welcome-setup",
        "The welcome and setup screen",
        "The first-run welcome: start a new work or choose a demo",
        "Settings",
        "light",
    ),
    Shot(
        "45-setup-basis",
        "The first setup step",
        "The basis step: a working title, two genres and the live cover preview",
        "Settings",
        "light",
    ),
    Shot(
        "25-dossiers",
        "Dossiers",
        "The novel's knowledge organized as dossiers with a character's dossier open",
        "Knowledge",
        "light",
        readme=True,
    ),
    Shot(
        "46-dossiers-dark",
        "Dossiers in dark",
        "The novel's knowledge as dossiers with a character open, in dark",
        "Knowledge",
        "dark",
    ),
    Shot(
        "26-sources",
        "Sources",
        "The empty sources archive and its upload door",
        "Knowledge",
        "light",
    ),
    Shot(
        "27-causality",
        "Causality",
        "The planned chain of cause and effect behind the story",
        "Planning",
        "light",
        readme=True,
    ),
    Shot(
        "47-causality-dark",
        "Causality in dark",
        "The planned chain of cause and effect behind the story, in the reader's stored dark theme",
        "Planning",
        "dark",
    ),
    Shot(
        "28-settings-hub",
        "The settings hub",
        "Language, appearance and the author profile",
        "Settings",
        "light",
        readme=True,
    ),
    Shot(
        "48-settings-hub-dark",
        "The settings hub in dark",
        "Language, appearance and the author profile, in the reader's stored dark theme",
        "Settings",
        "dark",
    ),
    Shot(
        "29-ai-rules",
        "AI rules",
        "The configured provider card and the create-provider form",
        "Settings",
        "light",
    ),
    Shot(
        "30-prompts",
        "Prompts",
        "The prompt catalog beside the selected prompt's editor and template",
        "Settings",
        "light",
        readme=True,
    ),
    Shot(
        "49-prompts-dark",
        "Prompts in dark",
        "The prompt catalog and editor, in the reader's stored dark theme",
        "Settings",
        "dark",
    ),
    Shot(
        "31-entity-create",
        "Create an entity",
        "The manual entity dialog beside the lore graph",
        "Assistant",
        "light",
    ),
    Shot(
        "32-entity-create-dark",
        "Create an entity in dark",
        "The same dialog in the reader's stored dark theme",
        "Assistant",
        "dark",
    ),
    Shot(
        "33-entity-interview",
        "The entity interview",
        "An answered interview and the proposal it built",
        "Assistant",
        "light",
        readme=True,
    ),
    Shot(
        "34-entity-interview-dark",
        "The entity interview in dark",
        "The same conversation and proposal in the reader's stored dark theme",
        "Assistant",
        "dark",
    ),
    Shot(
        "35-workspace-continuation",
        "The workspace with a continuation",
        "A chapter open in the scene editor and a grey continuation offered below the "
        "prose, with its Tab accept pill",
        "Writing",
        "light",
    ),
    Shot(
        "36-knowledge-dock",
        "The knowledge dock",
        "A consistency finding and the novel's entities beside the prose",
        "Knowledge",
        "light",
    ),
    Shot(
        "37-shelf",
        "The bookshelf",
        "Three novels with the latest-edited one offered for resuming",
        "Writing",
        "light",
    ),
    Shot(
        "38-shelf-dark",
        "The bookshelf in dark",
        "The same shelf in the reader's stored dark theme",
        "Writing",
        "dark",
    ),
    Shot(
        "39-graph",
        "The lore graph",
        "The novel's canon as three named entities and two relations, with the "
        "selected node's dossier",
        "Knowledge",
        "light",
    ),
    Shot(
        "40-graph-dark",
        "The lore graph in dark",
        "The same canon, canvas and dossier in the reader's stored dark theme",
        "Knowledge",
        "dark",
    ),
    Shot(
        "41-timeline",
        "The timeline",
        "The placed events in chronological order, with unordered drafts at the end",
        "Planning",
        "light",
    ),
    Shot(
        "42-timeline-dark",
        "The timeline in dark",
        "The same events and labels in the reader's stored dark theme",
        "Planning",
        "dark",
    ),
    Shot(
        "43-storyboard",
        "The storyboard",
        "Chapters as cards in their structure's columns with their scene counts and statuses",
        "Planning",
        "light",
    ),
    Shot(
        "44-storyboard-dark",
        "The storyboard in dark",
        "The same columns, cards and statuses in the reader's stored dark theme",
        "Planning",
        "dark",
    ),
)

README_SHOTS: tuple[Shot, ...] = tuple(shot for shot in SHOTS if shot.readme)

# A path whose change can alter a captured frame. This is the trigger table
# the screenshot decider used to carry on its own; it lives here now so the
# per-shot selection below and the decider fall back identically. The
# negative lookaheads drop the paths under the web prefixes that provably
# cannot change a frame: test/spec files and test helpers, typecheck-only
# config, and non-English catalogs (capture runs en-US). The vite config,
# package.json and postcss config stay triggering: they shape the bundle.
UI_PATH = re.compile(
    r"^(?:web/(?!.*\.(?:test|spec)\.[^/]+$|lib/test/"
    r"|lib/generated/catalogs/(?!en\.ts$)[^/]+\.ts$"
    r"|lib/generated/overlays\.ts$"
    r"|tsconfig(?:\.json|\.tsbuildinfo)$|\.gitignore$"
    r"|public/fonts/[^/]+\.txt$)"
    r"|app/capabilities/[^/]+/web/(?!.*\.(?:test|spec)\.[^/]+$"
    r"|i18n/(?!en\.json$)[^/]+\.json$)"
    r"|i18n/en\.json$"
    r"|scripts/screenshots\.py$|scripts/screenshot_manifest\.py$"
    r"|scripts/capture_clock\.py$)"
)

# The demonstrably surface-specific paths, verified against the import
# graph: a file appears here only when every component that imports it is
# itself confined to the listed shots' surface, so selecting those shots
# can never miss a frame the file can change. A pattern ending in "/" is a
# subtree confined to one surface (the interview and entity-create trees
# are also hosted, closed, by the graph and dossiers pages, hence their
# wider unions); the prompts capability's routes file is its only route.
# Every other triggering path - shared shell and tokens, capability
# catalogs and route tables, the other capture scripts, and anything
# unmapped - falls back to all shots in shots_for_paths. When in doubt,
# capture all.
_SHOT_PATHS: tuple[tuple[str, tuple[str, ...]], ...] = (
    # Writing: the shelf page, the workspace page (every frame on the
    # workspace route) and zen mode inside it.
    ("app/capabilities/writing/web/ShelfPage.tsx", ("37-shelf", "38-shelf-dark")),
    (
        "app/capabilities/writing/web/WorkspacePage.tsx",
        (
            "20-workspace-rebuilt",
            "21-workspace-rebuilt-dark",
            "22-zen",
            "23-zen-dark",
            "35-workspace-continuation",
            "36-knowledge-dock",
        ),
    ),
    ("app/capabilities/writing/web/ZenMode.tsx", ("22-zen", "23-zen-dark")),
    # Knowledge: dossiers and the entity dossier the graph page also shows,
    # the sources archive, the graph page, and the knowledge dock face. The
    # graph page also hosts the entity-create and interview frames, so its
    # page, layout and node snippets belong to those shots too.
    (
        "app/capabilities/knowledge/web/DossiersPage.tsx",
        ("25-dossiers", "46-dossiers-dark"),
    ),
    (
        "app/capabilities/knowledge/web/EntityDossier.tsx",
        ("25-dossiers", "46-dossiers-dark", "39-graph", "40-graph-dark"),
    ),
    (
        "app/capabilities/knowledge/web/DossierBody.tsx",
        (
            "25-dossiers",
            "46-dossiers-dark",
            "31-entity-create",
            "32-entity-create-dark",
            "33-entity-interview",
            "34-entity-interview-dark",
            "39-graph",
            "40-graph-dark",
        ),
    ),
    ("app/capabilities/knowledge/web/SourcesPage.tsx", ("26-sources",)),
    ("app/capabilities/knowledge/web/sources.ts", ("26-sources",)),
    (
        "app/capabilities/knowledge/web/LoreGraphPage.tsx",
        (
            "31-entity-create",
            "32-entity-create-dark",
            "33-entity-interview",
            "34-entity-interview-dark",
            "39-graph",
            "40-graph-dark",
        ),
    ),
    (
        "app/capabilities/knowledge/web/graphLayout.ts",
        (
            "31-entity-create",
            "32-entity-create-dark",
            "33-entity-interview",
            "34-entity-interview-dark",
            "39-graph",
            "40-graph-dark",
        ),
    ),
    ("app/capabilities/knowledge/web/KnowledgeDock.tsx", ("36-knowledge-dock",)),
    (
        "app/capabilities/knowledge/web/interview/",
        (
            "31-entity-create",
            "32-entity-create-dark",
            "33-entity-interview",
            "34-entity-interview-dark",
            "39-graph",
            "40-graph-dark",
        ),
    ),
    (
        "app/capabilities/knowledge/web/entityCreate/",
        (
            "25-dossiers",
            "46-dossiers-dark",
            "31-entity-create",
            "32-entity-create-dark",
            "33-entity-interview",
            "34-entity-interview-dark",
            "39-graph",
            "40-graph-dark",
        ),
    ),
    # Planning: one page tree per surface, plus the notice the causality
    # and storyboard pages share.
    (
        "app/capabilities/planning/web/CausalityPage.tsx",
        ("27-causality", "47-causality-dark"),
    ),
    (
        "app/capabilities/planning/web/TimelinePage.tsx",
        ("41-timeline", "42-timeline-dark"),
    ),
    (
        "app/capabilities/planning/web/timelineDialogs.tsx",
        ("41-timeline", "42-timeline-dark"),
    ),
    (
        "app/capabilities/planning/web/timelinePrimitives.tsx",
        ("41-timeline", "42-timeline-dark"),
    ),
    (
        "app/capabilities/planning/web/eventDialogs.tsx",
        ("41-timeline", "42-timeline-dark"),
    ),
    ("app/capabilities/planning/web/eventForm.ts", ("41-timeline", "42-timeline-dark")),
    (
        "app/capabilities/planning/web/StoryboardPage.tsx",
        ("43-storyboard", "44-storyboard-dark"),
    ),
    (
        "app/capabilities/planning/web/storyboardDialogs.tsx",
        ("43-storyboard", "44-storyboard-dark"),
    ),
    (
        "app/capabilities/planning/web/storyboardPrimitives.tsx",
        ("43-storyboard", "44-storyboard-dark"),
    ),
    (
        "app/capabilities/planning/web/sceneDrillIn.tsx",
        ("43-storyboard", "44-storyboard-dark"),
    ),
    (
        "app/capabilities/planning/web/confirmDialogs.tsx",
        ("43-storyboard", "44-storyboard-dark"),
    ),
    (
        "app/capabilities/planning/web/linkDialog.tsx",
        ("43-storyboard", "44-storyboard-dark"),
    ),
    (
        "app/capabilities/planning/web/remapDialog.tsx",
        ("43-storyboard", "44-storyboard-dark"),
    ),
    (
        "app/capabilities/planning/web/sceneEditDialog.tsx",
        ("43-storyboard", "44-storyboard-dark"),
    ),
    (
        "app/capabilities/planning/web/backfillNotice.tsx",
        ("27-causality", "47-causality-dark", "43-storyboard", "44-storyboard-dark"),
    ),
    # Prompts: the capability's one surface, route included.
    ("app/capabilities/prompts/web/routes.tsx", ("30-prompts", "49-prompts-dark")),
    ("app/capabilities/prompts/web/PromptsPage.tsx", ("30-prompts", "49-prompts-dark")),
    ("app/capabilities/prompts/web/PromptEditor.tsx", ("30-prompts", "49-prompts-dark")),
    ("app/capabilities/prompts/web/liveTest.tsx", ("30-prompts", "49-prompts-dark")),
    ("app/capabilities/prompts/web/refusal.tsx", ("30-prompts", "49-prompts-dark")),
    ("app/capabilities/prompts/web/promptsQuery.ts", ("30-prompts", "49-prompts-dark")),
    # Settings: the hub page and its own sections, the profile form the
    # AI-rules tasks section also renders, and the AI-rules subtree.
    (
        "app/capabilities/settings/web/SettingsPage.tsx",
        ("28-settings-hub", "48-settings-hub-dark"),
    ),
    (
        "app/capabilities/settings/web/AtelierDefaultsForm.tsx",
        ("28-settings-hub", "48-settings-hub-dark"),
    ),
    (
        "app/capabilities/settings/web/UpdatesSection.tsx",
        ("28-settings-hub", "48-settings-hub-dark"),
    ),
    (
        "app/capabilities/settings/web/profileForm.tsx",
        ("28-settings-hub", "48-settings-hub-dark", "29-ai-rules"),
    ),
    ("app/capabilities/settings/web/ai-rules/", ("29-ai-rules",)),
    # Setup: the welcome page and the first wizard step, the only setup
    # surfaces a frame shows.
    ("app/capabilities/setup/web/WelcomePage.tsx", ("24-welcome-setup",)),
    ("app/capabilities/setup/web/steps/BasisStep.tsx", ("45-setup-basis",)),
    # Capture tooling: the transcript stamp's clock pin. A label change
    # moves only the two interview frames' pixels - the zen pomodoro is
    # paused before it mounts, and every other time on screen is relative.
    ("scripts/capture_clock.py", ("33-entity-interview", "34-entity-interview-dark")),
)


def _mapped_shots(path: str) -> tuple[str, ...] | None:
    """The shots a demonstrably surface-specific path belongs to, if mapped."""
    for pattern, names in _SHOT_PATHS:
        if pattern.endswith("/"):
            if path.startswith(pattern):
                return names
        elif path == pattern:
            return names
    return None


def shots_for_paths(changed: Iterable[str]) -> list[str] | None:
    """Which shots a change to changed can alter, in manifest order.

    Only paths mapped to a surface in _SHOT_PATHS narrow the selection.
    Any other path that can change a frame - a shared or global file, or
    one nobody mapped - returns None: capture every shot rather than
    guess. Paths that cannot change a frame are ignored, so an empty list
    means nothing needs capturing.
    """
    selected: set[str] = set()
    for path in changed:
        if not UI_PATH.match(path):
            continue
        names = _mapped_shots(path)
        if names is None:
            return None
        selected.update(names)
    return [shot.name for shot in SHOTS if shot.name in selected]


def selection_is_full(shots: str) -> bool:
    """Whether a comma-separated decide selection covers the whole manifest.

    The comparison is set-based against this checkout's manifest, so order
    and duplicates do not matter; an empty or unknown name makes it False.
    The screenshots publish step uses it to tell a full capture (which may
    mirror onto a pending branch) from a subset capture (which must not).
    """
    selected = {name.strip() for name in shots.split(",") if name.strip()}
    return selected == {shot.name for shot in SHOTS}


def files_for_shots(selection: str) -> list[str]:
    """The repository paths a comma-separated shot selection owns, sorted.

    The screenshots publish step builds its ``media_push --assert`` arguments
    from this: one path per selected master frame, so a partial capture
    asserts exactly the frames it produced and fetched main keeps its own
    bytes for every unselected frame. Each name must exist in the manifest -
    the selection comes from the decide job against the same manifest - so an
    unknown name is a bug and raises.
    """
    names = {name.strip() for name in selection.split(",") if name.strip()}
    by_name = {shot.name: shot for shot in SHOTS}
    unknown = sorted(names - by_name.keys())
    if unknown:
        raise ValueError(f"unknown shot name {unknown[0]!r} (of {', '.join(unknown)})")
    return sorted(f"assets/screenshots/{by_name[name].filename}" for name in names)


def validate_shots(shots: Sequence[Shot]) -> None:
    """Reject a manifest the capture and index cannot honour."""
    seen: set[str] = set()
    for shot in shots:
        if not _NAME.fullmatch(shot.name):
            raise ValueError(
                f"shot name {shot.name!r} must match two digits, a dash and lowercase words"
            )
        if shot.name in seen:
            raise ValueError(f"duplicate shot name {shot.name!r}")
        seen.add(shot.name)
        if shot.theme not in {"light", "dark"}:
            raise ValueError(f"shot {shot.name!r} has unknown theme {shot.theme!r}")
        if shot.group not in _GROUP_ORDER:
            raise ValueError(f"shot {shot.name!r} has unknown group {shot.group!r}")
        if _CONTROL.search(shot.title) or _CONTROL.search(shot.caption):
            raise ValueError(f"shot {shot.name!r} text must not contain control characters")
        if not shot.title.strip() or not shot.caption.strip():
            raise ValueError(f"shot {shot.name!r} needs a title and a caption")


def render_index(shots: Sequence[Shot]) -> str:
    """Render the browsable collection index for ``docs/screenshots/README.md``."""
    validate_shots(shots)
    lines = [
        "# Screenshot collection",
        "",
        "These frames are captured from the running Narrare application. Dark frames "
        "show the reader's stored theme, not the operating system's.",
        "",
        STAND_IN_DISCLOSURE,
        "",
    ]
    for group in _GROUP_ORDER:
        members = [shot for shot in shots if shot.group == group]
        if not members:
            continue
        lines.extend((f"## {group}", ""))
        for shot in members:
            title = _escape_markdown(shot.title)
            caption = _escape_markdown(shot.caption)
            lines.extend(
                (
                    f"### {title}",
                    "",
                    f"![{caption}]({_LINK_ROOT}/{shot.filename})",
                    "",
                    caption,
                    "",
                )
            )
    return "\n".join(lines).rstrip() + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    """The module's CLI: print the paths a shot selection owns, one per line."""
    parser = argparse.ArgumentParser(
        prog="scripts.screenshot_manifest",
        description="Print the repository paths a shot selection owns.",
    )
    parser.add_argument(
        "--files-for-shots",
        metavar="SHOTS",
        help=(
            'comma-separated shot names; prints one "assets/screenshots/<file>" path '
            "per line, sorted"
        ),
    )
    args = parser.parse_args(argv)
    if args.files_for_shots is None:
        parser.error("nothing to do: pass --files-for-shots")
    try:
        for path in files_for_shots(args.files_for_shots):
            print(path)
    except ValueError as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    sys.exit(main())

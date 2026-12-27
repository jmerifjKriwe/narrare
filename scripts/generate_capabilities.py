#!/usr/bin/env python3
"""Write every generated view of the capability facts and the language list.

Sources of truth: ``app/capabilities/*/capability.yaml`` — facts only (spec §4) —
``i18n/registry/locales.json`` for the set and the display order of the
languages, ``i18n/*.json`` for the shared text, and
``app/capabilities/*/web/i18n/*.json`` for each capability's own text, with
``i18n/overlays/formality/*.json`` carrying sparse formal variants. The
registry and the central catalogs list the same languages, one entry each, so
nothing declares a language twice. Nineteen views, none hand-edited, all
committed:

* ``app/generated/capabilities.py`` — the registry ``app/api/main.py``
  cross-checks against the mounted routers at startup;
* ``app/generated/operations.py`` — the operation registry ``app/api/``
  reads, beside its comparison with the task, prompt and help inventories;
* ``web/lib/generated/operations.ts`` — the typed operation view the screens
  read, with bindings checked against the generated client and text keys
  against the merged catalog;
* ``web/lib/generated/capabilities.ts`` — the nav entries the home page renders,
  with title keys the TypeScript compiler checks against the merged catalog;
* ``app/generated/locales.py`` — the languages, for anything server-side that
  validates one;
* ``web/lib/generated/catalogs.ts`` — the imports, the ``Locale`` union, the
  ``localeOrder`` line and the eager source catalog; ``i18n/registry/locales.json``
  supplies the language set and the ``localeOrder`` line, so a new registry
  entry or capability catalog needs no TypeScript edit;
* ``web/lib/generated/overlays.ts`` — the sparse formal variants, one import
  per language that carries an overlay; a new overlay appears on the next
  ``just generate``;
* ``web/lib/generated/errorCodes.ts`` — the kernel's error codes as one typed
  union, so a refusal and the web's mapping cannot name different vocabularies;
* ``web/lib/generated/routes.ts`` — the capability route table the router
  mounts, one import per capability that owns ``web/routes.tsx``, and the
  composition points of two conventions: dockRoutes factories are called with
  the exported workspaceRoute and settingsRoutes factories with the exported
  settingsRoute, so capabilities never import each other;
* ``web/lib/generated/workspace.ts`` — the shell's workspace-route id, a leaf
  module so chrome imports no route table;
* ``web/lib/generated/docks.ts`` — the dock registry the workspace renders its
  dock tabs from, one row per dock factory a capability exports in its
  ``dockRoutes``: a new dock appears by existing, with zero generator changes.
  The workspace's host capability may itself be among those rows (#870:
  writing's lore dock stands beside knowledge's, both parented at writing's
  workspace route);
* ``web/lib/generated/settingsPages.ts`` — the settings registry the settings
  hub renders its cluster list from, one row per capability exporting
  ``settingsRoutes``: a new cluster appears by existing, with zero generator
  changes;
* ``web/lib/generated/commands.ts`` — the command registry the palette
  renders and filters, one import per capability owning
  ``web/commands.ts(x)``, aggregated in the palette's row order;
* ``web/lib/generated/recovery.ts`` — the recovery build registry the
  shell's delivery plugin reads, one row per capability folder owning a
  ``build.ts`` (the folder name is the mount the shell serves the build
  at): what is delivered stays composed in the capability, how it is
  delivered stays in the shell. A new build appears by existing;
* ``web/lib/generated/structures.ts`` — the storyboard structure registry
  the switcher offers, one row per structure in
  ``app/capabilities/planning/structures.py``: a new structure appears by
  existing, with zero switcher edits;
* ``web/lib/generated/help.ts`` — the help registry the UI resolves by
  surface, one group per topic under ``app/capabilities/*/web/help/``:
  a new topic appears by existing, with zero generator changes;
* ``web/lib/generated/demos.ts`` — the demo corpus the setup wizard's picker
  reads, one row per bundled archive: a demo added to the corpus appears on
  the next ``just generate``;
* ``docs/user/INDEX.md`` — one row per capability per locale, with the table's
  own words read from the catalogs;
* ``docs/user/help-coverage.md`` — which capabilities ship help, in which
  languages, one table per capability the help scan found.

One output per language other than the source stands beside those views:
``web/lib/generated/catalogs/<identifier>.ts`` carries that language's merged
catalog as a lazy module, alongside the eager ``catalogs`` map above, which
holds the source language only; every other language is one of those lazy
modules, fetched by ``catalogLoaders`` on first read.

A capability without a ``web/`` directory has no UI: it contributes no nav
row, no route import, no INDEX row, no catalog import, no dock, command,
settings or help entry. Its facts stay in the backend registry — the routers
still mount it. A capability that owns ``web/`` must carry a title key every
merged catalog resolves; a typo stops generation with the file and the key
named.

Adding a language is therefore one line in the registry, one central file plus
one file per capability that owns text, then ``just generate``. A field no view
reads is deleted from the Facts schema; a view no consumer reads is deleted
with it. ``just generate`` runs this after the facts change.
"""

import importlib.util
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

import yaml

from app.capabilities.planning.structures import STRUCTURES
from app.kernel.errors import ErrorCode
from app.kernel.interchange import parse_archive
from app.kernel.interchange.demos import DEMOS as KERNEL_DEMOS
from app.kernel.interchange.demos import demo_tree
from app.kernel.language_tag import LANGUAGE_TAG, LANGUAGE_TAG_MAX_LENGTH
from app.kernel.operations import Effect, Operation, RetiredOperation

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

# The capability whose registry STRUCTURES is: the structures view is that
# capability's UI contribution — the switcher offers its rows — so it emits
# rows only while the capability owns a web/ directory too.
STRUCTURES_OWNER = "planning"

# The source language leads the views; the registry orders the switcher.
SOURCE_LOCALE = "en"

# The registry: the languages and their display order, one entry each. It and
# the central catalogs must list the same set.
REGISTRY = "i18n/registry/locales.json"

# Keys the generated views read by name. A catalog missing one stops generation
# instead of rendering an empty table header.
REQUIRED_DOC_KEYS = (
    "locale.name",
    "docs.table.capability",
    "docs.table.path",
    "docs.table.nav",
    "docs.table.needs",
    "needs.llm",
    "needs.embeddings",
)

INTERNAL_ONLY_TASKS: dict[str, str] = {}
"""Reserved explicit-exception list, today empty and pinned by a test.

No exclusions are applied today: `operation_gaps` reads every registry key and
reports it as described or not yet described. An entry would need its consumer
and inventory handling added with the first real exception; until then this list
documents that there is none and has no runtime effect or separate group.
"""


@dataclass(frozen=True)
class Facts:
    """One capability's facts, validated from the yaml and normalised on load.

    Absence is normalised: a missing ``path`` is ``None`` and a missing
    ``nav`` is ``False``, so no view has to know the yaml's optional shape.
    ``title`` is ``None`` only for a capability without ``web/``: no generated
    view renders a title for it, so the field exists only while a view reads
    it.
    """

    id: str
    title: str | None
    path: str | None
    needs: tuple[str, ...]
    nav: bool


@dataclass(frozen=True)
class Dock:
    """One row of the dock registry: one dock factory as the workspace
    sees it — identity, owning capability, route and catalog key, nothing
    else. A capability exporting several factories contributes several
    rows; ``capability`` is the folder every row of that export shares."""

    id: str
    capability: str
    path: str
    title_key: str


@dataclass(frozen=True)
class SettingsPage:
    """One row of the settings registry: a capability's settings page as the
    hub sees it — identity, route and catalog key, nothing else."""

    id: str
    path: str
    title_key: str


@dataclass(frozen=True)
class OperationsModule:
    """One capability's operations.py declaration: active rows and retired IDs."""

    operations: tuple[Operation, ...]
    retired: tuple[RetiredOperation, ...] = ()


@dataclass(frozen=True)
class OperationGaps:
    """The four inventory groups the generator prints after writing the views."""

    described: tuple[str, ...]
    undescribed: tuple[str, ...]
    help_without_operation: tuple[str, ...]
    operations_without_help: tuple[str, ...]


def registry_locales(root: Path) -> tuple[str, ...]:
    """The languages in the registry's display order.

    The registry is the one list: a code it carries without a central catalog,
    or a central catalog it does not carry, stops generation naming the file
    and the offender. A malformed or duplicate code, or a registry without the
    source language, stops it the same way.
    """
    source = root / REGISTRY
    if not source.is_file():
        raise SystemExit(f"{source} is missing: it lists the languages and their display order")
    try:
        loaded = json.loads(source.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise SystemExit(f"{source}: not valid JSON: {error}") from error
    if not isinstance(loaded, dict) or set(cast("dict[str, object]", loaded)) != {"locales"}:
        raise SystemExit(f"{source}: the registry is one object with one `locales` list")
    raw = cast("dict[str, object]", loaded)["locales"]
    not_codes = f"{source}: `locales` is a list of language codes"
    if not isinstance(raw, list):
        raise SystemExit(not_codes)
    entries = cast("list[object]", raw)
    if not all(isinstance(code, str) for code in entries):
        raise SystemExit(not_codes)
    codes = tuple(cast("list[str]", entries))
    seen: set[str] = set()
    for code in codes:
        if len(code) > LANGUAGE_TAG_MAX_LENGTH or LANGUAGE_TAG.fullmatch(code) is None:
            raise SystemExit(
                f"{source}: {code!r} is not a language tag — two or three lowercase"
                f" letters, then subtags of one to eight letters or digits, at most"
                f" {LANGUAGE_TAG_MAX_LENGTH} characters"
            )
        if code in seen:
            raise SystemExit(f"{source}: {code!r} is listed twice; a language appears once")
        seen.add(code)
    if SOURCE_LOCALE not in seen:
        raise SystemExit(f"{source}: the source locale {SOURCE_LOCALE!r} is not a member")
    missing = [
        f"i18n/{code}.json" for code in codes if not (root / "i18n" / f"{code}.json").is_file()
    ]
    if missing:
        raise SystemExit(f"{source}: entries without a central catalog: {missing}")
    strangers = sorted(
        f"i18n/{path.stem}.json" for path in (root / "i18n").glob("*.json") if path.stem not in seen
    )
    if strangers:
        raise SystemExit(f"{source}: central catalogs the registry does not list: {strangers}")
    return codes


def locales(root: Path) -> tuple[str, ...]:
    """Every language the catalog carries: the source first, then registry order."""
    return (SOURCE_LOCALE, *(code for code in registry_locales(root) if code != SOURCE_LOCALE))


def catalog_sources(root: Path, known: tuple[str, ...]) -> dict[str, tuple[Path, ...]]:
    """Every file one locale's catalog is merged from.

    The central ``i18n/<locale>.json`` leads — it carries the shared text — and
    each capability's ``web/i18n/<locale>.json`` follows,
    sorted by capability id. A capability that carries an ``i18n`` directory
    must carry every locale: a half-translated capability would render one
    language from its file and another from nowhere.
    """
    central = root / "i18n"
    capabilities = root / "app" / "capabilities"
    sources: dict[str, list[Path]] = {locale: [central / f"{locale}.json"] for locale in known}
    if capabilities.is_dir():
        for folder in sorted(capabilities.iterdir()):
            i18n = folder / "web" / "i18n"
            if not i18n.is_dir():
                continue
            strangers = sorted(path.stem for path in i18n.glob("*.json") if path.stem not in known)
            if strangers:
                raise SystemExit(
                    f"{i18n}: catalogs for languages the central catalog does"
                    f" not carry: {strangers}"
                )
            for locale in known:
                source = i18n / f"{locale}.json"
                if not source.is_file():
                    raise SystemExit(
                        f"{source} is missing: {folder.name} carries an i18n"
                        f" directory, so it must carry every catalog locale"
                        f" ({', '.join(known)})"
                    )
                sources[locale].append(source)
    return {locale: tuple(paths) for locale, paths in sources.items()}


def load_catalog(source: Path) -> dict[str, str]:
    """One catalog file, checked for the shape and order the merge relies on."""
    loaded = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise SystemExit(f"{source}: a catalog is a JSON object")
    catalog: dict[str, str] = {}
    for key, value in cast("dict[object, object]", loaded).items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise SystemExit(f"{source}: every key and value is a string")
        catalog[key] = value
    keys = list(catalog)
    if keys != sorted(keys):
        raise SystemExit(
            f"{source}: keys are not sorted; one stable order keeps a new key"
            " where it belongs instead of at the end"
        )
    return catalog


def catalogs(root: Path, known: tuple[str, ...]) -> dict[str, dict[str, str]]:
    """Merge every source per locale, refusing a key with two owners."""
    sources = catalog_sources(root, known)
    loaded: dict[str, dict[str, str]] = {}
    for locale in known:
        merged: dict[str, str] = {}
        owner: dict[str, Path] = {}
        for source in sources[locale]:
            for key, value in load_catalog(source).items():
                if key in merged:
                    raise SystemExit(
                        f"{key!r} is defined in both {owner[key]} and {source}; a key has one owner"
                    )
                merged[key] = value
                owner[key] = source
        missing = [key for key in REQUIRED_DOC_KEYS if key not in merged]
        if missing:
            raise SystemExit(f"{root / 'i18n' / f'{locale}.json'}: missing keys {missing}")
        loaded[locale] = merged
    # Every locale carries the source catalog's keys: a missing key would fall
    # through to a blank label, an extra one would be dead copy. The generated
    # TypeScript assignment catches this too, but the generator can name the
    # locale and the keys before the build does.
    source_keys = set(loaded[SOURCE_LOCALE])
    for locale in known:
        if locale == SOURCE_LOCALE:
            continue
        keys = set(loaded[locale])
        missing = sorted(source_keys - keys)
        extra = sorted(keys - source_keys)
        if missing or extra:
            raise SystemExit(
                f"{locale} catalog does not match {SOURCE_LOCALE}: missing {missing}, extra {extra}"
            )
    return loaded


def facts(
    root: Path, known: tuple[str, ...], loaded: dict[str, dict[str, str]]
) -> tuple[Facts, ...]:
    """Load every capability.yaml, validating what the views rely on.

    The registry reads every capability: the backend mounts a router for
    each one, ``web/`` or not. A capability that owns a ``web/`` directory
    renders UI rows from its facts, so it must declare a title key and that
    key must resolve in every merged catalog — a missing or typo'd key stops
    generation here, naming the file and the key, instead of vanishing from
    the nav and the INDEX. A capability without ``web/`` reads no title: no
    view renders one, so the field is optional and its value is not checked.

    ``path`` and ``nav`` may be absent: a capability whose surface lives on
    another capability's page declares neither, and an empty ``path`` counts
    as absent. No view may print the absent path as a word; the nav skips
    the entry and the INDEX has a dash for it.
    """
    present = web_ids(root)
    entries: list[Facts] = []
    for folder in sorted((root / "app" / "capabilities").iterdir()):
        source = folder / "capability.yaml"
        if not source.exists():
            continue
        raw = yaml.safe_load(source.read_text(encoding="utf-8"))
        unknown = set(raw) - {"id", "title", "path", "needs", "nav"}
        if unknown:
            raise SystemExit(f"{source}: unknown fields {sorted(unknown)}; facts only (spec §4)")
        entry = Facts(
            id=raw["id"],
            title=raw.get("title"),
            path=raw.get("path") or None,
            needs=tuple(sorted(raw["needs"])),
            nav=bool(raw.get("nav", False)),
        )
        if entry.id != folder.name:
            raise SystemExit(f"{source}: id {entry.id!r} must match the folder name")
        unknown_needs = set(entry.needs) - {"llm", "embeddings"}
        if unknown_needs:
            raise SystemExit(f"{source}: unknown needs {sorted(unknown_needs)}")
        if entry.nav and entry.path is None:
            raise SystemExit(f"{source}: nav is true but path is absent; a nav entry needs a path")
        if entry.id in present:
            if entry.title is None:
                raise SystemExit(f"{source}: a capability that owns web/ must declare a title key")
            for locale in known:
                if entry.title not in loaded[locale]:
                    raise SystemExit(
                        f"{source}: title key {entry.title!r} missing from the"
                        f" merged {locale} catalog"
                    )
        entries.append(entry)
    if not entries:
        raise SystemExit("no capability.yaml found under app/capabilities/")
    return tuple(entries)


def web_ids(root: Path) -> frozenset[str]:
    """The capabilities that own a ``web/`` directory — the ones with a UI.

    This is the one rule the UI views share: a capability without the
    directory contributes no nav row, no INDEX row, no help row, no
    structures rows, while its facts stay in the backend registry.
    """
    capabilities = root / "app" / "capabilities"
    if not capabilities.is_dir():
        return frozenset()
    return frozenset(folder.name for folder in capabilities.iterdir() if (folder / "web").is_dir())


def ui_facts(entries: tuple[Facts, ...], root: Path) -> tuple[Facts, ...]:
    """The facts the UI views render rows for.

    A row needs a capability that owns a ``web/`` directory — the one
    rule, ``web_ids``. The title key every row renders is already
    guaranteed: ``facts`` stops generation when a web-owning capability has
    no key or its key resolves nowhere, so no row reaches a view with blank
    words.
    """
    present = web_ids(root)
    return tuple(entry for entry in entries if entry.id in present)


def _title_key(entry: Facts) -> str:
    """A UI row's title key; only a capability ``ui_facts`` kept reaches this."""
    if entry.title is None:
        raise SystemExit(f"app/capabilities/{entry.id}: a UI row needs its title key")
    return entry.title


def python_locales(known: tuple[str, ...]) -> str:
    """The server-side view: what a locale value is validated against."""
    literal = ", ".join(f'"{locale}"' for locale in known)
    trailing = "," if len(known) == 1 else ""
    return (
        '"""Generated by scripts/generate_capabilities.py from the locale registry — DO NOT EDIT.\n'
        "\n"
        "The languages the catalog carries, in the registry's display order with\n"
        "the source language first. A new registry entry appears here on the next\n"
        "`just generate`.\n"
        '"""\n'
        "\n"
        f"LOCALES: tuple[str, ...] = ({literal}{trailing})\n"
        f'SOURCE_LOCALE = "{SOURCE_LOCALE}"\n'
    )


def _identifier(value: str) -> str:
    """A locale code or capability id as a TypeScript identifier fragment."""
    return re.sub(r"[^0-9A-Za-z_]", "_", value)


def _ts_property(value: str) -> str:
    """An object key: bare while it is already a valid identifier, quoted otherwise."""
    return value if _identifier(value) == value else f'"{value}"'


def _catalog_imports(
    root: Path, sources: tuple[Path, ...], locale: str, prefix: str
) -> tuple[list[str], list[str]]:
    """One language's import lines and the aliases its merged object spreads.

    ``prefix`` is the relative step from the generated file to the repo root:
    the eager catalog map and its lazy one-language module sit one directory
    apart, so they pass different prefixes and share the source resolution,
    the central-file detection and the alias names.
    """
    loc = _identifier(locale)
    imports: list[str] = []
    aliases: list[str] = []
    for source in sources:
        if source == root / "i18n" / f"{locale}.json":
            alias = f"{loc}_central"
        else:
            capability = source.parents[2].name
            alias = f"{loc}_{_identifier(capability)}"
        imports.append(f'import {alias} from "{prefix}{source.relative_to(root).as_posix()}";\n')
        aliases.append(alias)
    return imports, aliases


def typescript_endonyms(root: Path, known: tuple[str, ...]) -> str:
    """The endonyms table: each language's own name, from its central catalog.

    The catalog's language set orders the rows; each language's name is its own
    catalog's ``locale.name``, so no view spells a language's name in code.
    """
    rows = "".join(
        f"  {_ts_property(locale)}:"
        f" {_ts_string(load_catalog(root / 'i18n' / f'{locale}.json')['locale.name'])},\n"
        for locale in known
    )
    return (
        "// Each language in its own words, read from its catalog's locale.name.\n"
        "export const endonyms: Record<Locale, string> = {\n"
        f"{rows}"
        "};\n"
    )


def typescript_catalog_module(root: Path, known: tuple[str, ...], locale: str) -> str:
    """One language's merged catalog as a lazy module.

    The module sits one directory below the eager ``catalogs.ts``, so its
    imports step up one level further. It imports ``Catalog`` as a type only —
    erased by the compiler — and satisfies it, so the loader map and the module
    it loads never form a runtime cycle.
    """
    loc = _identifier(locale)
    imports, aliases = _catalog_imports(
        root, catalog_sources(root, known)[locale], locale, "../../../../"
    )
    merged = (
        f"const {loc}_merged = {{\n" + "".join(f"  ...{alias},\n" for alias in aliases) + "};\n"
    )
    return (
        "// Generated by scripts/generate_capabilities.py from"
        f" i18n/{locale}.json and app/capabilities/*/web/i18n/{locale}.json"
        " — DO NOT EDIT.\n"
        "// One language's merged catalog, loaded the first time a reader picks\n"
        "// that language. The type import is erased; the loader map owns the\n"
        "// runtime import.\n"
        'import type { Catalog } from "../catalogs";\n'
        f"{''.join(imports)}"
        "\n"
        f"{merged}"
        "\n"
        f'export const locale = "{locale}" as const;\n'
        f"export default {loc}_merged satisfies Catalog;\n"
    )


def lazy_catalog_outputs(root: Path, known: tuple[str, ...]) -> dict[str, str]:
    """One lazy module per language other than the source, keyed by its path."""
    return {
        f"web/lib/generated/catalogs/{_identifier(locale)}.ts": typescript_catalog_module(
            root, known, locale
        )
        for locale in known
        if locale != SOURCE_LOCALE
    }


def typescript_catalogs(
    root: Path, known: tuple[str, ...], order: tuple[str, ...] | None = None
) -> str:
    """The web-side view: the source catalog eagerly, one loader per other.

    ``known`` is the catalog's language set in ``locales`` order; ``order`` is
    the registry's display order, which the switcher reads from ``localeOrder``.
    Only the source language is bundled: every other language is a lazy module
    under ``web/lib/generated/catalogs/``, fetched when it is first read.
    """
    sources = catalog_sources(root, known)
    source_identifier = _identifier(SOURCE_LOCALE)
    imports, aliases = _catalog_imports(root, sources[SOURCE_LOCALE], SOURCE_LOCALE, "../../../")
    merged = (
        f"const {source_identifier}_merged = {{\n"
        + "".join(f"  ...{alias},\n" for alias in aliases)
        + "};\n"
    )
    union = ", ".join(f'"{locale}"' for locale in known)
    ordered = ", ".join(f'"{locale}"' for locale in (known if order is None else order))
    loaders = "".join(
        f'  {_ts_property(locale)}: () => import("./catalogs/{_identifier(locale)}"),\n'
        for locale in known
        if locale != SOURCE_LOCALE
    )
    return (
        "// Generated by scripts/generate_capabilities.py from\n"
        "// i18n/registry/locales.json for the language set and the localeOrder\n"
        "// line, i18n/*.json for the shared text, and\n"
        "// app/capabilities/*/web/i18n/*.json for each capability's text\n"
        "// — DO NOT EDIT. A capability's text is merged over the shared catalog;\n"
        "// a new registry entry or capability file appears on the next\n"
        "// `just generate`.\n"
        f"{''.join(imports)}"
        "\n"
        f"export const locales = [{union}] as const;\n"
        f"export const localeOrder = [{ordered}] as const satisfies readonly Locale[];\n"
        "export type Locale = (typeof locales)[number];\n"
        "\n"
        f"{merged}"
        "\n"
        "// The source catalog is bundled; every other language is a lazy module\n"
        "// fetched the first time a reader reads it. Typed against the source\n"
        "// catalog, so a key missing in any language is a build error at that\n"
        "// module's assignment, not a blank label at runtime.\n"
        f"export const catalogs = {{ {_ts_property(SOURCE_LOCALE)}: {source_identifier}_merged }}"
        f' as const satisfies Record<"{SOURCE_LOCALE}", Catalog>;\n'
        "\n"
        f"export type Catalog = typeof {source_identifier}_merged;\n"
        "export type CatalogModule = { locale: Locale; default: Catalog };\n"
        "\n"
        f"{typescript_endonyms(root, known)}"
        "\n"
        "// One lazy loader per language other than the source: the module is\n"
        "// fetched the first time the shell reads that language.\n"
        "export const catalogLoaders: { [L in Exclude<Locale, "
        f'"{SOURCE_LOCALE}">]: () => Promise<CatalogModule> }} = {{\n'
        f"{loaders}}};\n"
    )


def overlay_sources(
    root: Path, known: tuple[str, ...], loaded: dict[str, dict[str, str]]
) -> dict[str, dict[str, str]]:
    """The sparse formal variants, checked against the merged catalogs.

    A key absent from an overlay falls through to the base catalog, so the
    overlay is opt-in and a new base string works in both registers until
    someone writes its formal wording. The source locale has no overlay: its
    language has no formality distinction. There is no de/fr key parity —
    French already speaks the neutral register in its base catalog, so a
    parity rule would force it to repeat strings it already has.

    A variant whose base string the merged catalog does not carry is a
    typo or dead copy — either way it would fall through silently, so
    generation stops with the keys named instead.
    """
    directory = root / "i18n" / "overlays" / "formality"
    if not directory.is_dir():
        return {}
    strangers = sorted(path.stem for path in directory.glob("*.json") if path.stem not in known)
    if strangers:
        raise SystemExit(
            f"{directory}: overlays for languages the catalog does not carry: {strangers}"
        )
    if (directory / f"{SOURCE_LOCALE}.json").exists():
        raise SystemExit(
            f"{directory / f'{SOURCE_LOCALE}.json'}: the source locale has no formality overlay"
        )
    overlays: dict[str, dict[str, str]] = {}
    for locale in known:
        source = directory / f"{locale}.json"
        if not source.is_file():
            continue
        overlay = load_catalog(source)
        unknown = [key for key in overlay if key not in loaded[locale]]
        if unknown:
            raise SystemExit(f"{source}: keys not in the {locale} catalog: {unknown}")
        empty = [key for key, value in overlay.items() if not value.strip()]
        if empty:
            raise SystemExit(f"{source}: empty values {empty}")
        if overlay:
            overlays[locale] = overlay
    return overlays


def typescript_overlays(known: tuple[str, ...], overlays: dict[str, dict[str, str]]) -> str:
    """The web-side view: one sparse overlay import per language that has one.

    A locale whose overlay file carries no variants emits no import at all —
    an empty mapping would be a second, quieter way of saying nothing.
    """
    imports = "".join(
        f"import {_identifier(locale)}_overlay from"
        f' "../../../i18n/overlays/formality/{locale}.json";\n'
        for locale in known
        if overlays.get(locale)
    )
    mapping = "".join(
        f'  "{locale}": {_identifier(locale)}_overlay,\n'
        for locale in known
        if overlays.get(locale)
    )
    return (
        "// Generated by scripts/generate_capabilities.py from\n"
        "// i18n/overlays/formality/*.json — DO NOT EDIT.\n"
        "// Sparse formal variants; a key absent here falls through to the base\n"
        "// catalog. English has no overlay: it has no formality distinction.\n"
        'import type { Locale } from "./catalogs";\n'
        f"{imports}"
        "\n"
        "export const overlays: Partial<Record<Locale, Record<string, string>>> = {\n"
        f"{mapping}"
        "};\n"
    )


def typescript_error_codes() -> str:
    """The web-side view: the kernel's error codes, one typed list on both sides.

    The members come from ``ErrorCode`` in declaration order. The web's
    exhaustive mapping is typed against ``ErrorCode``, so a code the backend
    can emit and the web cannot name — or one without a catalog sentence —
    is a build error rather than a failure the reader sees in English.
    """
    members = "".join(f'  "{code}",\n' for code in ErrorCode)
    return (
        "// Generated by scripts/generate_capabilities.py from"
        " app/kernel/errors.py — DO NOT EDIT.\n"
        "// The kernel's error codes, in declaration order. A failure's code is\n"
        "// a member on both sides of the wire; the web's exhaustive mapping is\n"
        "// typed against ErrorCode, so a code without a sentence cannot appear\n"
        "// unnoticed.\n"
        "\n"
        f"export const ERROR_CODES = [\n{members}] as const;\n"
        "\n"
        "export type ErrorCode = (typeof ERROR_CODES)[number];\n"
        "\n"
        "export function isErrorCode(value: unknown): value is ErrorCode {\n"
        "  return (ERROR_CODES as readonly unknown[]).includes(value);\n"
        "}\n"
    )


def python_registry(entries: tuple[Facts, ...]) -> str:
    """The app-side view: the registry main.py cross-checks at startup."""

    def needs_literal(entry: Facts) -> str:
        # Double quotes because ruff format rewrites single ones, and the
        # trailing comma keeps a one-element tuple a tuple.
        joined = ", ".join(f'"{need}"' for need in entry.needs)
        trailing = "," if len(entry.needs) == 1 else ""
        return f"({joined}{trailing})"

    rows = "".join(
        "    Capability(\n"
        f'        id="{entry.id}",\n'
        f"        needs={needs_literal(entry)},\n"
        "    ),\n"
        for entry in entries
    )
    return (
        '"""Generated by scripts/generate_capabilities.py — DO NOT EDIT.\n'
        "\n"
        "Source: app/capabilities/*/capability.yaml. The app-side view of the capability\n"
        "facts; `app/api/main.py` cross-checks it against the mounted routers and logs\n"
        "one line per capability at startup.\n"
        '"""\n'
        "\n"
        "from dataclasses import dataclass\n"
        "\n"
        "\n"
        "@dataclass(frozen=True)\n"
        "class Capability:\n"
        "    id: str\n"
        "    needs: tuple[str, ...]\n"
        "\n"
        "\n"
        "CAPABILITIES: tuple[Capability, ...] = (\n"
        f"{rows})\n"
    )


def typescript_nav(entries: tuple[Facts, ...], root: Path) -> str:
    """The web-side view: the nav entries the home page renders.

    The rows come from ``ui_facts``: the view applies the one UI-less rule
    itself, the way ``docs_index`` does, so no caller has to remember it.
    """
    rows = "".join(
        f'  {{ id: "{entry.id}", path: "{entry.path}", titleKey: "{_title_key(entry)}" }},\n'
        for entry in ui_facts(entries, root)
        if entry.nav and entry.path
    )
    return (
        "// Generated by scripts/generate_capabilities.py from"
        " app/capabilities/*/capability.yaml — DO NOT EDIT.\n"
        "// The web-side view of the capability facts: the home page navigation. The\n"
        "// title keys are checked against the merged English catalog by the compiler,\n"
        "// so a missing i18n key fails the build.\n"
        'import { catalogs } from "./catalogs";\n'
        "\n"
        "export const nav = [\n"
        f"{rows}] as const satisfies ReadonlyArray<{{\n"
        "  id: string;\n"
        "  path: string;\n"
        "  titleKey: keyof typeof catalogs.en;\n"
        "}>;\n"
    )


def route_sources(root: Path) -> dict[str, str]:
    """Every capability's routes.tsx source, keyed by capability, sorted."""
    return {
        folder.name: (folder / "web" / "routes.tsx").read_text(encoding="utf-8")
        for folder in sorted((root / "app" / "capabilities").iterdir())
        if (folder / "web" / "routes.tsx").is_file()
    }


def _workspace_path(source: str, capability: str) -> str:
    """The workspace route's path literal, traced through the export's alias.

    Raise SystemExit if the alias, createRoute declaration, or path cannot be read.
    """
    alias = re.search(r"export const workspaceRoute = (\w+)", source)
    declaration = re.search(rf"const {alias.group(1)} = createRoute\(", source) if alias else None
    literal = re.search(r'path: "([^"]+)"', source[declaration.end() :]) if declaration else None
    if literal is None:
        raise SystemExit(
            f"app/capabilities/{capability}/web/routes.tsx: workspaceRoute must alias"
            " a `const <name> = createRoute(…)` whose path literal the scan can"
            " read — the dock registry derives its rows' paths from it"
        )
    return literal.group(1)


def _dock_paths(source: str, capability: str) -> list[str]:
    """Every path literal inside the dockRoutes export, in source order.

    Raise SystemExit unless at least one path is found before ``] as const;``.
    """
    block = re.search(r"export const dockRoutes\b.*?\] as const;", source, re.DOTALL)
    literals = re.findall(r'path: "([^"]+)"', block.group(0)) if block else []
    if not literals:
        raise SystemExit(
            f"app/capabilities/{capability}/web/routes.tsx: the dock registry"
            f" reads the path literals from the dockRoutes export, found"
            f" {len(literals)} — a dock export carries at least one factory"
        )
    return literals


def _settings_route_path(source: str, capability: str) -> str:
    """The settings route's path literal, traced through the export's alias.

    Raise SystemExit if the alias, createRoute declaration, or path cannot be read.
    """
    alias = re.search(r"export const settingsRoute = (\w+)", source)
    declaration = re.search(rf"const {alias.group(1)} = createRoute\(", source) if alias else None
    literal = re.search(r'path: "([^"]+)"', source[declaration.end() :]) if declaration else None
    if literal is None:
        raise SystemExit(
            f"app/capabilities/{capability}/web/routes.tsx: settingsRoute must alias"
            " a `const <name> = createRoute(…)` whose path literal the scan can"
            " read — the settings registry derives its rows' paths from it"
        )
    return literal.group(1)


def _settings_path(source: str, capability: str) -> str:
    """The one path literal inside the settingsRoutes export.

    Raise SystemExit unless exactly one path is found before ``] as const;``.
    """
    block = re.search(r"export const settingsRoutes\b.*?\] as const;", source, re.DOTALL)
    literals = re.findall(r'path: "([^"]+)"', block.group(0)) if block else []
    if len(literals) != 1:
        raise SystemExit(
            f"app/capabilities/{capability}/web/routes.tsx: the settings"
            f" registry reads exactly one path literal from the settingsRoutes"
            f" export, found {len(literals)} — one settings page per"
            " capability; extend the registry contract before exporting several"
        )
    return literals[0]


@dataclass(frozen=True)
class DockScan:
    """The dock convention as one scan of the route sources reads it: the
    registry rows and the one capability whose workspace route hosts them."""

    docks: tuple[Dock, ...]
    host: str | None


def scan_docks(sources: dict[str, str]) -> DockScan:
    """The dock convention, discovered from the route sources.

    Discovery is a substring scan, not a parse — the caveat that keeps this
    honest: a capability counts as a dock when its routes.tsx contains
    ``export const dockRoutes`` and as the host when it contains ``export
    const workspaceRoute``. The host export must alias a createRoute
    declaration with a readable path; each dock export must contain at least
    one path literal before ``] as const;``. A capability exporting several
    factories contributes one row per factory, in source order: a single
    factory keeps the capability's own id and ``<capability>.dockTitle``,
    several derive ``<capability>.<segment>`` and
    ``<capability>.<segment>DockTitle`` from the path literal. The host may
    also export dockRoutes itself: the two counts are independent scans, so
    a host that contributes docks contributes rows in its own registry, in
    source order beside the other capabilities' rows (#870's lore dock, and
    beside it the free chat's narratrix dock). No host and
    no docks returns an empty scan. Raise SystemExit for multiple hosts, docks
    without a host, unreadable paths, or duplicate full dock paths. Other
    source drift may still require inspection of the generated output.
    """
    docks = [
        capability for capability, text in sources.items() if "export const dockRoutes" in text
    ]
    hosts = [
        capability for capability, text in sources.items() if "export const workspaceRoute" in text
    ]
    if len(hosts) > 1:
        raise SystemExit(
            f"{len(hosts)} capabilities export workspaceRoute ({hosts}); the"
            " dock convention parents every dock under exactly one workspace"
        )
    if docks and not hosts:
        raise SystemExit(
            f"dockRoutes exported by {docks}, but no capability exports"
            " workspaceRoute to parent them under"
        )
    if not hosts:
        return DockScan(docks=(), host=None)
    workspace = _workspace_path(sources[hosts[0]], hosts[0])
    row_list: list[Dock] = []
    for capability in docks:
        segments = _dock_paths(sources[capability], capability)
        for segment in segments:
            if len(segments) == 1:
                dock_id, title_key = capability, f"{capability}.dockTitle"
            else:
                dock_id = f"{capability}.{segment}"
                title_key = f"{capability}.{segment}DockTitle"
            row_list.append(
                Dock(
                    id=dock_id,
                    capability=capability,
                    path=f"{workspace}/{segment}",
                    title_key=title_key,
                )
            )
    rows = tuple(row_list)
    # Two capabilities' docks resolving to the same full path would render two
    # registry rows behind one route: both tabs navigate identically. The
    # guard names every capability at the path, so the message alone points
    # at the fix.
    owners: dict[str, list[str]] = {}
    for dock in rows:
        owners.setdefault(dock.path, []).append(dock.id)
    for path, names in owners.items():
        if len(names) > 1:
            raise SystemExit(
                f"capabilities {names} resolve their docks to the same path"
                f" ({path}); the dock registry is one row per path"
            )
    return DockScan(docks=rows, host=hosts[0])


@dataclass(frozen=True)
class SettingsScan:
    """The settings convention as one scan of the route sources reads it: the
    registry rows and the one capability whose settings route hosts them."""

    rows: tuple[SettingsPage, ...]
    host: str | None


def scan_settings(sources: dict[str, str]) -> SettingsScan:
    """The settings convention, discovered from the route sources.

    Discovery is a substring scan, not a parse — the caveat that keeps this
    honest: a capability counts as a settings page when its routes.tsx
    contains ``export const settingsRoutes`` and as the host when it
    contains ``export const settingsRoute`` as a whole word — ``settingsRoutes``
    contains that substring, so the bare check would read every contributor
    as a host. The host export must alias a createRoute declaration with a
    readable path; each settings export must contain exactly one path
    literal before ``] as const;``. No host and no rows returns an empty
    scan. Raise SystemExit for multiple hosts, rows without a host,
    unreadable paths, or duplicate full page paths. Other source drift may
    still require inspection of the generated output.
    """
    pages = [
        capability for capability, text in sources.items() if "export const settingsRoutes" in text
    ]
    hosts = [
        capability
        for capability, text in sources.items()
        if re.search(r"export const settingsRoute\b", text)
    ]
    if len(hosts) > 1:
        raise SystemExit(
            f"{len(hosts)} capabilities export settingsRoute ({hosts}); the"
            " settings convention parents every page under exactly one"
            " settings route"
        )
    if pages and not hosts:
        raise SystemExit(
            f"settingsRoutes exported by {pages}, but no capability exports"
            " settingsRoute to parent them under"
        )
    if not hosts:
        return SettingsScan(rows=(), host=None)
    settings_route = _settings_route_path(sources[hosts[0]], hosts[0])
    rows = tuple(
        SettingsPage(
            id=capability,
            path=f"{settings_route}/{_settings_path(sources[capability], capability)}",
            title_key=f"{capability}.heading",
        )
        for capability in pages
    )
    # Two capabilities' pages resolving to the same full path would put two
    # registry rows behind one route: the hub would list two clusters that
    # navigate identically. The guard names every capability at the path,
    # so the message alone points at the fix.
    owners: dict[str, list[str]] = {}
    for page in rows:
        owners.setdefault(page.path, []).append(page.id)
    for path, names in owners.items():
        if len(names) > 1:
            raise SystemExit(
                f"capabilities {names} resolve their settings pages to the"
                f" same path ({path}); the settings registry is one row per"
                " path"
            )
    return SettingsScan(rows=rows, host=hosts[0])


@dataclass(frozen=True)
class HelpTopicLocale:
    """One help topic's text in one language: its title and its raw markdown
    body, exactly as the file holds them."""

    locale: str
    title: str
    body: str  # raw markdown body (without frontmatter)


@dataclass(frozen=True)
class HelpTopic:
    """One help topic as the scan reads it: identity and placement read from
    the source language's frontmatter, plus every locale the topic exists in."""

    capability: str
    slug: str
    surfaces: tuple[str, ...]
    order: int | None
    locales: tuple[str, ...]  # sorted, en first
    locale_data: tuple[HelpTopicLocale, ...]


@dataclass(frozen=True)
class HelpCapability:
    """One capability's help topics, sorted by slug."""

    capability: str
    topics: tuple[HelpTopic, ...]


class HelpScanError(SystemExit):
    """A help scan validation failure; SystemExit so `just generate` stops
    with the message and nothing else."""


def _split_frontmatter(source: Path, text: str) -> tuple[dict[object, object], str]:
    """One topic file's frontmatter mapping and the markdown body after it.

    The block sits between the opening ``---`` and the first closing ``---``
    line; the body is everything after the closing delimiter's newline and
    may be empty. Anything else — no opening delimiter, no closing one, a
    closing delimiter with trailing characters, YAML that is not a mapping —
    is a malformed topic.
    """
    if not text.startswith("---"):
        raise HelpScanError(f"{source}: a help topic starts with a --- frontmatter block")
    closing = text.find("\n---", 3)
    if closing < 0:
        raise HelpScanError(f"{source}: the frontmatter block has no closing ---")
    rest = text[closing + 4 :]
    if rest.startswith("\r\n"):
        rest = rest[2:]
    elif rest.startswith("\n"):
        rest = rest[1:]
    elif rest:
        raise HelpScanError(f"{source}: the closing --- must sit on its own line")
    try:
        loaded = yaml.safe_load(text[3:closing])
    except yaml.YAMLError as error:
        raise HelpScanError(f"{source}: frontmatter is not valid YAML: {error}") from error
    if not isinstance(loaded, dict):
        raise HelpScanError(f"{source}: the frontmatter block is a mapping of fields")
    return cast("dict[object, object]", loaded), rest


def _is_slug(value: str) -> bool:
    """A capability id or topic slug: lowercase letters, digits and
    hyphens, starting with a letter. This is the documented format, and it
    is also what makes the value safe to interpolate into the generated
    TypeScript string literals and import paths without escaping."""
    return bool(re.fullmatch(r"[a-z][a-z0-9-]*", value))


def scan_help(root: Path) -> tuple[HelpCapability, ...]:
    """The help convention, discovered from the capability folders.

    A capability carries help when ``app/capabilities/<id>/web/help/``
    exists. Its locale subdirectories hold the topics, one ``<slug>.md`` per
    topic; the file's presence is the contract, so a new topic or a new
    language appears on the next `just generate` with zero generator
    changes. Unlike the route scans this one reads the files: frontmatter
    must parse as a mapping, ``topic`` must equal the filename stem,
    ``title`` must be non-empty prose and must equal the body's first
    heading text — the dialog stands its pane heading down only on that
    exact match, so a drifted heading would print the title twice —
    ``surfaces`` a list of surface identifiers (the UI owns which exist, so
    they are not checked against a closed set) and ``order`` an optional
    int — surfaces and order are read
    from the source language's file, which every topic must have. Locale
    subdirectories are checked against ``locales(root)`` so a typo'd code
    stops generation instead of orphaning its prose, and a help directory
    that carries no topic file at all stops instead of registering an empty
    capability. A capability that owns a ``web/`` directory — a UI — must
    ship en topics: a capability named by its ``capability.yaml`` that owns
    ``web/`` but has no help directory stops generation, naming each such
    capability and its missing ``web/help/en/`` directory. A capability
    without ``web/`` owes no help and is simply absent.
    Raise HelpScanError — a SystemExit — for every one of these.
    """
    capabilities_dir = root / "app" / "capabilities"
    folders = sorted(capabilities_dir.iterdir()) if capabilities_dir.is_dir() else []
    help_dirs = {
        folder.name: folder / "web" / "help"
        for folder in folders
        if (folder / "web" / "help").is_dir()
    }
    ui_ids = web_ids(root)
    missing = [
        folder.name
        for folder in folders
        if (folder / "capability.yaml").exists()
        and folder.name in ui_ids
        and folder.name not in help_dirs
    ]
    if missing:
        named = ", ".join(
            f"{name} (app/capabilities/{name}/web/help/{SOURCE_LOCALE}/)" for name in missing
        )
        raise HelpScanError(
            f"UI capabilities without en help topics: {named} — every capability"
            f" that owns a web/ directory ships at least one {SOURCE_LOCALE} topic"
        )
    if not help_dirs:
        return ()
    for capability in help_dirs:
        if not _is_slug(capability):
            raise HelpScanError(
                f"app/capabilities/{capability}: capability id must be a"
                f" lowercase, hyphenated slug (was {capability!r})"
            )
    known = locales(root)
    capabilities: list[HelpCapability] = []
    for capability, help_dir in help_dirs.items():
        stray_files = sorted(path.name for path in help_dir.iterdir() if not path.is_dir())
        if stray_files:
            raise HelpScanError(
                f"{help_dir}: stray files in the help root must live under a"
                f" locale directory: {stray_files}"
            )
        strangers = sorted(
            path.name for path in help_dir.iterdir() if path.is_dir() and path.name not in known
        )
        if strangers:
            raise HelpScanError(
                f"{help_dir}: help for languages the central catalog does"
                f" not carry: {strangers} (the catalog carries {', '.join(known)})"
            )
        files: dict[str, dict[str, Path]] = {}
        for locale in known:
            for topic_file in sorted((help_dir / locale).glob("*.md")):
                files.setdefault(topic_file.stem, {})[locale] = topic_file
        if not files:
            raise HelpScanError(
                f"{help_dir}: help present but no source language — topics"
                f" live under locale directories ({', '.join(known)}), at"
                f" least {SOURCE_LOCALE}/"
            )
        topics: list[HelpTopic] = []
        for slug in sorted(files):
            if not _is_slug(slug):
                raise HelpScanError(
                    f"{help_dir}: topic slug {slug!r} must be a lowercase,"
                    f" hyphenated slug (a-z, 0-9, -)"
                )
            source = files[slug].get(SOURCE_LOCALE)
            if source is None:
                raise HelpScanError(
                    f"{help_dir}/{SOURCE_LOCALE}/{slug}.md is missing: every"
                    f" topic has an {SOURCE_LOCALE} file — it is the source language"
                )
            present = files[slug]
            ordered = [code for code in known if code in present]
            surfaces: tuple[str, ...] = ()
            order: int | None = None
            locale_data: list[HelpTopicLocale] = []
            for locale in ordered:
                frontmatter, body = _split_frontmatter(
                    present[locale], present[locale].read_text(encoding="utf-8")
                )
                unknown_fields = cast("set[str]", set(frontmatter)) - {
                    "topic",
                    "title",
                    "surfaces",
                    "order",
                }
                if unknown_fields:
                    raise HelpScanError(
                        f"{present[locale]}: unknown frontmatter fields"
                        f" {sorted(unknown_fields)} (allowed: topic, title, surfaces, order)"
                    )
                topic = frontmatter.get("topic")
                if topic != slug:
                    raise HelpScanError(
                        f"{present[locale]}: frontmatter topic {topic!r} must"
                        f" equal the filename stem {slug!r}"
                    )
                title = frontmatter.get("title")
                if not isinstance(title, str) or not title.strip():
                    raise HelpScanError(f"{present[locale]}: title must be a non-empty string")
                raw_surfaces = frontmatter.get("surfaces")
                if not isinstance(raw_surfaces, list) or not all(
                    isinstance(surface, str) for surface in cast("list[object]", raw_surfaces)
                ):
                    raise HelpScanError(
                        f"{present[locale]}: surfaces must be a list of surface identifiers"
                    )
                raw_order = frontmatter.get("order")
                if raw_order is not None and (
                    not isinstance(raw_order, int) or isinstance(raw_order, bool)
                ):
                    raise HelpScanError(f"{present[locale]}: order must be an int")
                if locale == SOURCE_LOCALE:
                    surfaces = tuple(cast("list[str]", raw_surfaces))
                    order = raw_order if isinstance(raw_order, int) else None
                # The body's first heading is the topic's title in prose:
                # the dialog compares the two exactly (after stripping
                # emphasis markers) and stands its pane heading down only
                # on a match, so a drifted heading prints the title twice.
                first_line = next((line.strip() for line in body.splitlines() if line.strip()), "")
                hashes = len(first_line) - len(first_line.lstrip("#"))
                rest = first_line[hashes:]
                heading = (
                    rest.strip().replace("*", "").replace("`", "").strip()
                    if 1 <= hashes <= 6 and rest.startswith((" ", "\t"))
                    else None
                )
                if heading != title:
                    raise HelpScanError(
                        f"{present[locale]}: body first heading {heading!r} must"
                        f" equal the frontmatter title {title!r} (expected {title!r})"
                    )
                locale_data.append(HelpTopicLocale(locale=locale, title=title, body=body))
            topics.append(
                HelpTopic(
                    capability=capability,
                    slug=slug,
                    surfaces=surfaces,
                    order=order,
                    locales=tuple(ordered),
                    locale_data=tuple(locale_data),
                )
            )
        capabilities.append(HelpCapability(capability=capability, topics=tuple(topics)))
    return tuple(capabilities)


# Topics without an explicit order sort after every ordered topic in their
# surface's list: 1000 sits far enough past any hand-written order that the
# two never interleave by accident.
HELP_ORDER_DEFAULT = 1000


def _ts_string(value: str) -> str:
    """One prose string as a TypeScript double-quoted literal, json-ish
    escaped: backslash and quote first, then the characters a multi-line
    YAML scalar could smuggle into a title."""
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def typescript_help(root: Path) -> str:
    """The web-side view: the help registry the UI resolves by surface.

    One group per topic, in scan order (capability id, then slug), keyed by
    the canonical ``<capability>.<slug>`` id. Each group carries every locale
    the topic exists in as a lazy ``?raw`` import, stripped of its YAML
    frontmatter by the emitted ``stripFrontmatter`` — a topic's markdown
    body is fetched only when a reader asks for it, never bundled eagerly,
    and the metadata the scan read never reaches the reader as text.
    ``helpFor`` does the locale resolution: the requested locale when the
    topic carries it, otherwise the source language with ``fallback`` set —
    a missing translation degrades to English, never to nothing. Groups and
    titles carry only what the scan already validated; the import paths are
    written as full literals because Vite resolves dynamic imports by
    pattern-matching the literal text.
    """
    scan = scan_help(root)
    groups = ""
    for capability in scan:
        for topic in capability.topics:
            entries = "".join(
                f"      {_ts_string(entry.locale)}: {{"
                f" title: {_ts_string(entry.title)},"
                f' load: () => import("../../../app/capabilities/{capability.capability}'
                f'/web/help/{entry.locale}/{topic.slug}.md?raw")\n'
                f"                  .then((m) => stripFrontmatter(m.default)) }},\n"
                for entry in topic.locale_data
            )
            surfaces = ", ".join(_ts_string(surface) for surface in topic.surfaces)
            order = topic.order if topic.order is not None else HELP_ORDER_DEFAULT
            groups += (
                "  {\n"
                f'    id: "{capability.capability}.{topic.slug}",\n'
                f'    capability: "{capability.capability}",\n'
                f'    topic: "{topic.slug}",\n'
                f"    surfaces: [{surfaces}],\n"
                f"    order: {order},\n"
                "    locales: {\n"
                f"{entries}"
                "    },\n"
                "  },\n"
            )
    table = (
        f"export const helpGroups: readonly HelpGroup[] = [\n{groups}];"
        if groups
        else "export const helpGroups: readonly HelpGroup[] = [];"
    )
    return (
        "// Generated by scripts/generate_capabilities.py from\n"
        "// app/capabilities/*/web/help/ — DO NOT EDIT.\n"
        "// The help registry: one group per topic, keyed by the canonical\n"
        "// <capability>.<slug> id. Bodies are lazy ?raw imports, stripped of\n"
        "// their frontmatter by stripFrontmatter below, and helpFor\n"
        "// resolves the requested locale, falling back to the source language\n"
        "// with fallback set where a topic has no translation in it. A new\n"
        "// topic appears here by existing, with zero generator changes.\n"
        "\n"
        "export interface HelpTopic {\n"
        "  id: string;\n"
        "  capability: string;\n"
        "  topic: string;\n"
        "  title: string;\n"
        "  surfaces: readonly string[];\n"
        "  locale: string;\n"
        "  fallback: boolean;\n"
        "  load: () => Promise<string>;\n"
        "}\n"
        "\n"
        "export interface HelpGroup {\n"
        "  id: string;\n"
        "  capability: string;\n"
        "  topic: string;\n"
        "  surfaces: readonly string[];\n"
        "  order: number;\n"
        "  locales: Record<string, { title: string; load: () => Promise<string> }>;\n"
        "}\n"
        "\n"
        "// A topic file opens with its YAML frontmatter between two --- lines\n"
        "// (the scan rejects a file without the block or its closing line);\n"
        "// the body a reader sees is everything after the closing delimiter.\n"
        "function stripFrontmatter(text: string): string {\n"
        '  if (!text.startsWith("---")) return text;\n'
        '  const closing = text.indexOf("\\n---", 3);\n'
        "  if (closing < 0) return text;\n"
        "  const rest = text.slice(closing + 4);\n"
        '  if (rest.startsWith("\\r\\n")) return rest.slice(2);\n'
        '  if (rest.startsWith("\\n")) return rest.slice(1);\n'
        '  return rest === "" ? rest : text;\n'
        "}\n"
        "\n"
        f"{table}\n"
        "\n"
        "export function helpFor(surface: string, locale?: string): HelpTopic[] {\n"
        f'  const wanted = locale ?? "{SOURCE_LOCALE}";\n'
        "  return helpGroups\n"
        "    .filter((group) => group.surfaces.includes(surface))\n"
        "    .sort((a, b) => a.order - b.order\n"
        "      || (a.topic < b.topic ? -1 : a.topic > b.topic ? 1 : 0))\n"
        "    .map((group) => {\n"
        "      const localized = group.locales[wanted];\n"
        f'      const picked = localized ?? group.locales["{SOURCE_LOCALE}"]!;\n'
        "      return {\n"
        "        id: group.id,\n"
        "        capability: group.capability,\n"
        "        topic: group.topic,\n"
        "        title: picked.title,\n"
        "        surfaces: group.surfaces,\n"
        f'        locale: localized ? wanted : "{SOURCE_LOCALE}",\n'
        "        fallback: !localized,\n"
        "        load: picked.load,\n"
        "      };\n"
        "    });\n"
        "}\n"
    )


def help_coverage(root: Path) -> str:
    """The reader-side view: which capabilities ship help, in which languages.

    One ``## <capability>`` section per capability the help scan found, in
    scan order (alphabetical by id); its table is one row per topic (by
    slug) and one column per catalog locale in ``locales()`` order — a
    ``—`` marks a translation the topic does not carry yet. The scan
    refuses a UI capability (one that owns ``web/``) with no en help
    topics, so every UI capability appears here and the report never lists
    missing help. A capability without ``web/`` owes no help: it is absent
    from the report entirely.
    """
    scan = scan_help(root)
    known = locales(root)
    columns = " | ".join(known)
    rule = " | ".join(["---"] * (len(known) + 1))
    blocks: list[str] = []
    for capability in scan:
        rows = "".join(
            f"| {topic.slug} | "
            + " | ".join("✓" if locale in topic.locales else "—" for locale in known)
            + " |\n"
            for topic in capability.topics
        )
        blocks.append(f"## {capability.capability}\n\n| Topic | {columns} |\n| {rule} |\n{rows}")
    return (
        "<!-- Generated by scripts/generate_capabilities.py from"
        " app/capabilities/*/web/help/ — DO NOT EDIT. -->\n"
        "<!-- A — marks a translation the topic does not carry yet."
        " Regenerate with `just generate`. -->\n"
        "\n"
        "# Help coverage\n"
        "\n"
        "One row per topic under each capability that ships help. Every UI"
        " capability must ship at least one en topic; the generator refuses"
        " otherwise.\n"
        "\n" + "\n".join(blocks)
    )


def workspace_route_id(sources: dict[str, str]) -> str | None:
    """The TanStack route id of the one capability that owns the workspace."""
    host = next(
        (name for name, text in sources.items() if "export const workspaceRoute" in text),
        None,
    )
    if host is None:
        return None
    source = sources[host]
    match = re.search(r'export const workspaceRouteId = "([^"]+)"', source)
    if match is None:
        raise SystemExit(
            f"app/capabilities/{host}/web/routes.tsx: the workspace route must"
            " export `workspaceRouteId` beside `workspaceRoute` — the shell's"
            " breakpoint reads the route id, and a path literal is not the"
            " same fact"
        )
    return match.group(1)


def typescript_workspace(root: Path) -> str:
    """The shell's workspace-route id, a leaf module so chrome imports no route table."""
    route_id = workspace_route_id(route_sources(root))
    value = "null" if route_id is None else f'"{route_id}"'
    return (
        "// Generated by scripts/generate_capabilities.py from"
        " app/capabilities/*/web/routes.tsx — DO NOT EDIT.\n"
        "// The workspace route id the shell compares against; a capability\n"
        "// that owns no workspace route leaves this null.\n"
        f"export const workspaceRouteId: string | null = {value};\n"
    )


def typescript_routes(root: Path) -> str:
    """The web-side view: the capability route table the router mounts."""
    sources = route_sources(root)
    found = tuple(sources)
    # The dock convention, discovered from the sources by the same scan the
    # registry view reads: a capability exports ``dockRoutes`` (factories
    # that parent routes at another capability's workspace) and exactly one
    # exports ``workspaceRoute``. No facts file is involved — the export is
    # the whole contract, and this table is the one place the two sides meet.
    scan = scan_docks(sources)
    docks = tuple(dict.fromkeys(dock.capability for dock in scan.docks))
    hosts = [scan.host] if scan.host is not None else []
    # The settings convention, discovered by the same scan the registry view
    # reads: a capability exports ``settingsRoutes`` (factories that parent
    # pages at the one settings route) and exactly one exports
    # ``settingsRoute`` — the dock convention one level down in the URL
    # space. Nothing contributes until a capability exports, so the table
    # comes out unchanged until then.
    settings_found = scan_settings(sources)
    settings = tuple(page.id for page in settings_found.rows)
    settings_hosts = [settings_found.host] if settings_found.host is not None else []

    def import_names(capability: str) -> str:
        """Name the route exports this capability contributes to the composed table."""
        names = f"routes as {capability}"
        if capability in docks:
            names += f", dockRoutes as {capability}Docks"
        if docks and capability in hosts:
            names += ", workspaceRoute"
        if capability in settings:
            names += f", settingsRoutes as {capability}Settings"
        if settings and capability in settings_hosts:
            names += ", settingsRoute"
        return names

    imports = "".join(
        f"import {{ {import_names(capability)} }} from"
        f' "../../../app/capabilities/{capability}/web/routes";\n'
        for capability in found
    )
    dock_consts = "".join(
        f"const {capability}DockRoutes = {capability}Docks.map((dock) => dock(workspaceRoute));\n"
        for capability in docks
    )
    settings_consts = "".join(
        f"const {capability}SettingsRoutes ="
        f" {capability}Settings.map((page) => page(settingsRoute));\n"
        for capability in settings
    )
    spread = "".join(f"  ...{capability},\n" for capability in found)
    dock_spread = (
        "".join(f"  ...{capability}DockRoutes,\n" for capability in docks) if docks else ""
    )
    settings_spread = (
        "".join(f"  ...{capability}SettingsRoutes,\n" for capability in settings)
        if settings
        else ""
    )
    dock_note = (
        "  //\n"
        "  // Dock children come after every capability's own routes: the router\n"
        "  // initializes a route from its parent, so the workspace route must be\n"
        "  // in the table before the dock routes parented at it.\n"
        if docks
        else ""
    )
    settings_note = (
        "  //\n"
        "  // Settings children come after every capability's own routes: the\n"
        "  // router initializes a route from its parent, so the settings route\n"
        "  // must be in the table before the settings routes parented at it.\n"
        if settings
        else ""
    )
    dock_block = f"{dock_consts}\n" if dock_consts else ""
    settings_block = f"{settings_consts}\n" if settings_consts else ""
    settings_header = (
        "//\n"
        "// Settings composition: a capability may export settingsRoutes —\n"
        "// factories that take the settings route and return child routes\n"
        "// for it — and exactly one capability exports settingsRoute,\n"
        "// mirroring the dock convention one level down in the URL space.\n"
        if settings
        else ""
    )
    return (
        "// Generated by scripts/generate_capabilities.py from"
        " app/capabilities/*/web/routes.tsx — DO NOT EDIT.\n"
        "// The capability route table: the router mounts exactly this. A\n"
        "// capability that owns no routes.tsx is simply absent, and a new one\n"
        "// appears on the next `just generate`.\n"
        "//\n"
        "// as const, no annotation: the tuple of concrete route types carries\n"
        "// each route's literal path into addChildren, which keeps a wrong\n"
        "// `to=` a build error.\n"
        "//\n"
        "// Dock composition: a capability may export dockRoutes — factories\n"
        "// that take the workspace route and return child routes for it — and\n"
        "// exactly one capability exports workspaceRoute. The call below\n"
        "// passes the workspace route into every factory: capabilities never\n"
        "// import each other; this generated table is the one composition\n"
        "// point.\n"
        f"{settings_header}"
        f"{imports}"
        "\n"
        f"{dock_block}{settings_block}"
        "export const capabilityRoutes = [\n"
        f"{spread}{dock_note}{dock_spread}{settings_note}{settings_spread}] as const;\n"
    )


def typescript_docks(root: Path) -> str:
    """The web-side view: the dock registry the workspace renders tabs from."""
    scan = scan_docks(route_sources(root))
    rows = "".join(
        f'  {{ id: "{dock.id}", path: "{dock.path}", titleKey: "{dock.title_key}" }},\n'
        for dock in scan.docks
    )
    table = (
        f"export const docks = [\n{rows}] as const" if rows else "export const docks = [] as const"
    )
    return (
        "// Generated by scripts/generate_capabilities.py from"
        " app/capabilities/*/web/routes.tsx — DO NOT EDIT.\n"
        "// The dock registry: one row per dock factory in a capability's\n"
        "// dockRoutes, sorted — the workspace renders one tab per row and\n"
        "// navigates to the row's path. A new dock appears here by adding its\n"
        "// dockRoutes, with zero generator changes.\n"
        "//\n"
        "// as const, no annotation: the literal path carries each row's route\n"
        "// into the tab's `to=` (a drifted row is a build error), and the\n"
        "// title keys are checked against the merged English catalog by the compiler.\n"
        'import { catalogs } from "./catalogs";\n'
        "\n"
        f"{table} satisfies ReadonlyArray<{{\n"
        "  id: string;\n"
        "  path: string;\n"
        "  titleKey: keyof typeof catalogs.en;\n"
        "}>;\n"
    )


def typescript_settings_pages(root: Path) -> str:
    """The web-side view: the settings registry the settings hub renders its
    cluster list from."""
    scan = scan_settings(route_sources(root))
    rows = "".join(
        f'  {{ id: "{page.id}", path: "{page.path}", titleKey: "{page.title_key}" }},\n'
        for page in scan.rows
    )
    table = (
        f"export const settingsPages = [\n{rows}] as const"
        if rows
        else "export const settingsPages = [] as const"
    )
    return (
        "// Generated by scripts/generate_capabilities.py from"
        " app/capabilities/*/web/routes.tsx — DO NOT EDIT.\n"
        "// The settings registry: one row per capability that exports\n"
        "// settingsRoutes, sorted — the settings hub renders one cluster per\n"
        "// row and navigates to the row's path. A new cluster appears here by\n"
        "// adding its settingsRoutes, with zero generator changes.\n"
        "//\n"
        "// as const, no annotation: the literal path carries each row's route\n"
        "// into the cluster's `to=` (a drifted row is a build error), and the\n"
        "// title keys are checked against the merged English catalog by the compiler.\n"
        'import { catalogs } from "./catalogs";\n'
        "\n"
        f"{table} satisfies ReadonlyArray<{{\n"
        "  id: string;\n"
        "  path: string;\n"
        "  titleKey: keyof typeof catalogs.en;\n"
        "}>;\n"
    )


# The palette's row order: a deliberate arrangement, not the folder sort.
# Writing leads (the editor's own commands first), then the app-wide
# surfaces. A command module outside this order stops generation instead of
# silently sliding to the end of the aggregation.
COMMAND_ORDER = ("writing", "settings", "prompts", "knowledge", "planning")


def scan_commands(root: Path) -> tuple[str, ...]:
    """The commands convention, discovered from the capability folders.

    The file's presence is the contract — ``app/capabilities/<id>/web/
    commands.ts(x)``, the same convention as ``web/routes.tsx`` — and, like
    the dock scan, discovery reads no contents: a commands file that never
    exports ``commands`` is not caught here, it surfaces as a build error at
    the generated import instead of a silently wrong registry row. Raise
    SystemExit for a capability holding both ``commands.ts`` and
    ``commands.tsx`` (the generated import is extension-less, so which one
    defines the commands would be ambiguous) and for a module outside
    ``COMMAND_ORDER`` — the palette's row order is an arrangement someone
    decided, and the generator does not extend it on its own.
    """
    found: set[str] = set()
    for folder in sorted((root / "app" / "capabilities").iterdir()):
        ts = folder / "web" / "commands.ts"
        tsx = folder / "web" / "commands.tsx"
        if ts.is_file() and tsx.is_file():
            raise SystemExit(
                f"app/capabilities/{folder.name}/web has commands.ts and"
                " commands.tsx; the generated import is extension-less, so"
                " which one defines the capability's commands is ambiguous"
                " — keep one"
            )
        if ts.is_file() or tsx.is_file():
            found.add(folder.name)
    strangers = sorted(found - set(COMMAND_ORDER))
    if strangers:
        raise SystemExit(
            f"{strangers} own command modules but sit outside the palette's"
            f" row order {list(COMMAND_ORDER)} — the order is a deliberate"
            " arrangement, so generation stops instead of appending:"
            " extend COMMAND_ORDER in scripts/generate_capabilities.py"
        )
    return tuple(capability for capability in COMMAND_ORDER if capability in found)


def typescript_commands(root: Path) -> str:
    """The web-side view: the command registry the palette renders and filters."""
    found = scan_commands(root)
    imports = "".join(
        f"import {{ commands as {capability}Commands }} from"
        f' "../../../app/capabilities/{capability}/web/commands";\n'
        for capability in found
    )
    spread = "".join(f"  ...{capability}Commands,\n" for capability in found)
    if not found:
        # No capability owns a commands module: the registry comes out empty
        # and carries no Command import either — the type's home module is
        # shell code that exists only while a palette reads it.
        return (
            "// Generated by scripts/generate_capabilities.py from"
            " app/capabilities/*/web/commands.ts(x) — DO NOT EDIT.\n"
            "// The command registry: one import per capability that owns a\n"
            "// commands module, aggregated in the palette's pinned row order\n"
            "// (COMMAND_ORDER in scripts/generate_capabilities.py). A new\n"
            "// command appears by existing; a capability outside the pinned\n"
            "// order stops generation instead of appending to it.\n"
            "\n"
            "export const commands = [] as const;\n"
        )
    table = f"export const commands = [\n{spread}] as const"
    return (
        "// Generated by scripts/generate_capabilities.py from"
        " app/capabilities/*/web/commands.ts(x) — DO NOT EDIT.\n"
        "// The command registry: one import per capability that owns a\n"
        "// commands module, aggregated in the palette's pinned row order\n"
        "// (writing, settings, prompts, knowledge, planning — COMMAND_ORDER in\n"
        "// scripts/generate_capabilities.py). A new command appears by\n"
        "// existing; a capability outside the pinned order stops generation\n"
        "// instead of appending to it.\n"
        "//\n"
        "// as const, no annotation: the rows keep their literal shape, and\n"
        "// the satisfies checks every row against Command — a titleKey\n"
        "// missing from the English catalog is a build error here.\n"
        'import type { Command } from "../commands";\n'
        "\n"
        f"{imports}\n"
        f"{table} satisfies ReadonlyArray<Command>;\n"
    )


def load_operations(root: Path, facts: tuple[Facts, ...]) -> dict[str, OperationsModule]:
    """Load every capability's operations.py declaration on its own.

    Each file is imported by path with importlib.util so a temporary
    repository loads the same way. A module outside the capability facts, one
    that fails to import, one without OPERATIONS, or a row of the wrong type
    stops generation naming the file.
    """
    capabilities = root / "app" / "capabilities"
    if not capabilities.is_dir():
        return {}
    known = {entry.id for entry in facts}
    declared: dict[str, OperationsModule] = {}
    for folder in sorted(capabilities.iterdir()):
        source = folder / "operations.py"
        if not source.is_file():
            continue
        if folder.name not in known:
            raise SystemExit(
                f"{source}: operations module sits in a folder the capability"
                f" facts do not list ({folder.name!r})"
            )
        module_name = f"_narrare_operations_{folder.name}"
        spec = importlib.util.spec_from_file_location(module_name, source)
        if spec is None or spec.loader is None:
            raise SystemExit(f"{source}: could not load an operations module")
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        except Exception as error:
            raise SystemExit(f"{source}: operations module failed to import: {error}") from error
        if "OPERATIONS" not in module.__dict__:
            raise SystemExit(f"{source}: operations module defines no OPERATIONS")
        raw_operations: object = module.__dict__["OPERATIONS"]
        if not isinstance(raw_operations, tuple) or any(
            not isinstance(row, Operation) for row in cast("tuple[object, ...]", raw_operations)
        ):
            raise SystemExit(f"{source}: OPERATIONS must be a tuple of Operation rows")
        operations = cast("tuple[Operation, ...]", raw_operations)
        raw_retired: object = module.__dict__.get("RETIRED", ())
        if not isinstance(raw_retired, tuple) or any(
            not isinstance(row, RetiredOperation) for row in cast("tuple[object, ...]", raw_retired)
        ):
            raise SystemExit(f"{source}: RETIRED must contain RetiredOperation rows")
        retired = cast("tuple[RetiredOperation, ...]", raw_retired)
        declared[folder.name] = OperationsModule(operations=operations, retired=retired)
    return declared


def task_inventory() -> tuple[str, ...]:
    """The registered model task keys, read from the live registry."""
    from app.kernel.llm.resolution import KNOWN_TASK_KEYS

    return tuple(KNOWN_TASK_KEYS)


def prompt_inventory() -> dict[str, str]:
    """Every registered prompt key mapped to the task key it rides."""
    from app.kernel.prompts import get_registry

    registry = get_registry()
    keys = registry.keys()
    return {key: registry.spec(key).task_key for key in keys}


def _help_inventory(root: Path) -> tuple[str, ...]:
    """Every generated help topic's canonical <capability>.<slug> ID."""
    return tuple(
        sorted(
            f"{capability.capability}.{topic.slug}"
            for capability in scan_help(root)
            for topic in capability.topics
        )
    )


def _operation_text_keys(operation: Operation) -> tuple[str, ...]:
    keys = [f"{operation.id}.title", f"{operation.id}.purpose"]
    if operation.limits:
        keys.append(f"{operation.id}.limits")
    return tuple(keys)


def validate_operations(
    declared: Mapping[str, OperationsModule],
    *,
    tasks: Collection[str],
    prompt_tasks: Mapping[str, str],
    help_ids: Collection[str],
    catalog_keys: Mapping[str, Collection[str]],
) -> list[str]:
    """Every declaration problem that stops generation, as a list of messages."""
    errors: list[str] = []
    task_set = set(tasks)
    topics = set(help_ids)
    owners_by_id: dict[str, list[str]] = {}
    operation_ids: set[str] = set()
    retired_rows: list[tuple[str, RetiredOperation]] = []
    for owner in sorted(declared):
        module = declared[owner]
        for operation in module.operations:
            operation_ids.add(operation.id)
            owners_by_id.setdefault(operation.id, []).append(owner)
            prefix = operation.id.split(".", 1)[0]
            if prefix != owner:
                errors.append(
                    f"{operation.id}: id prefix {prefix!r} does not match owner {owner!r}"
                )
            if operation.task is not None and operation.task not in task_set:
                errors.append(
                    f"{operation.id}: task {operation.task!r} is not in the task inventory"
                )
            for prompt in operation.prompts:
                if prompt not in prompt_tasks:
                    errors.append(
                        f"{operation.id}: prompt {prompt!r} is not in the prompt registry"
                    )
                elif prompt_tasks[prompt] != operation.task:
                    errors.append(
                        f"{operation.id}: prompt {prompt!r} belongs to task"
                        f" {prompt_tasks[prompt]!r}, not {operation.task!r}"
                    )
            if (operation.task is None) != (operation.check_target is None):
                errors.append(f"{operation.id}: check_target and task require each other")
            if operation.help is not None and operation.help not in topics:
                errors.append(
                    f"{operation.id}: help topic {operation.help!r} is not a generated help topic"
                )
            for locale in sorted(catalog_keys):
                present = catalog_keys[locale]
                for key in _operation_text_keys(operation):
                    if key not in present:
                        errors.append(
                            f"{operation.id}: text key {key!r} missing from locale {locale!r}"
                        )
        for retired in module.retired:
            prefix = retired.id.split(".", 1)[0]
            if prefix != owner:
                errors.append(
                    f"{retired.id}: retired id prefix {prefix!r} does not match owner {owner!r}"
                )
            owners_by_id.setdefault(retired.id, []).append(owner)
            retired_rows.append((owner, retired))
    for operation_id in sorted(owners_by_id):
        owners = owners_by_id[operation_id]
        if len(owners) > 1:
            unique_owners = sorted(set(owners))
            if len(unique_owners) == 1:
                errors.append(
                    f"{operation_id}: declared more than once by owner {unique_owners[0]!r}"
                )
            else:
                errors.append(f"{operation_id}: declared by owners {unique_owners!r}")
    for _, retired in retired_rows:
        if retired.id in operation_ids:
            errors.append(f"{retired.id}: retired operation ID is declared again")
        if retired.replaced_by not in operation_ids:
            errors.append(
                f"{retired.id}: replacement {retired.replaced_by!r} is not a declared operation"
            )
    return errors


def operation_gaps(
    declared: Mapping[str, OperationsModule],
    tasks: Collection[str],
    prompts: Mapping[str, str],
    help_ids: Collection[str],
) -> OperationGaps:
    """Sort registry keys, help topics and operations into the four groups."""
    operations = [
        operation for owner in sorted(declared) for operation in declared[owner].operations
    ]
    described_tasks = {operation.task for operation in operations if operation.task is not None}
    described_prompts = {prompt for operation in operations for prompt in operation.prompts}
    described_help = {operation.help for operation in operations if operation.help is not None}
    described: set[str] = set()
    undescribed: set[str] = set()
    help_without_operation: set[str] = set()
    operations_without_help: set[str] = set()
    for task in tasks:
        label = f"task:{task}"
        (described if task in described_tasks else undescribed).add(label)
    for prompt in prompts:
        label = f"prompt:{prompt}"
        (described if prompt in described_prompts else undescribed).add(label)
    for help_id in help_ids:
        label = f"help:{help_id}"
        (described if help_id in described_help else help_without_operation).add(label)
    for operation in operations:
        label = f"operation:{operation.id}"
        (described if operation.help is not None else operations_without_help).add(label)
    return OperationGaps(
        described=tuple(sorted(described)),
        undescribed=tuple(sorted(undescribed)),
        help_without_operation=tuple(sorted(help_without_operation)),
        operations_without_help=tuple(sorted(operations_without_help)),
    )


def _sorted_operations(
    declared: Mapping[str, OperationsModule],
) -> list[tuple[str, Operation]]:
    rows = [
        (owner, operation) for owner in sorted(declared) for operation in declared[owner].operations
    ]
    return sorted(rows, key=lambda row: (row[0], row[1].id))


def _sorted_retired(
    declared: Mapping[str, OperationsModule],
) -> list[tuple[str, RetiredOperation]]:
    rows = [(owner, retired) for owner in sorted(declared) for retired in declared[owner].retired]
    return sorted(rows, key=lambda row: (row[0], row[1].id))


def _py_text(value: str | None) -> str:
    return "None" if value is None else json.dumps(value)


def _py_strings(values: Collection[str]) -> str:
    items = [json.dumps(value) for value in values]
    if not items:
        return "()"
    if len(items) == 1:
        return f"({items[0]},)"
    return f"({', '.join(items)})"


def _ts_text(value: str | None) -> str:
    return "null" if value is None else _ts_string(value)


def python_operations(declared: Mapping[str, OperationsModule]) -> str:
    """The app-side view: OperationView rows and retired IDs, sorted."""
    rows: list[str] = []
    for owner, operation in _sorted_operations(declared):
        effects = tuple(str(effect) for effect in operation.effects)
        limits_key = f"{operation.id}.limits" if operation.limits else None
        values = [
            ("id", _py_text(operation.id)),
            ("owner", _py_text(owner)),
            ("binding", _py_text(operation.binding)),
            ("effects", _py_strings(effects)),
            ("version", str(operation.version)),
            ("task", _py_text(operation.task)),
            ("check_target", _py_text(operation.check_target)),
            ("prompts", _py_strings(operation.prompts)),
            ("help", _py_text(operation.help)),
            ("title_key", _py_text(f"{operation.id}.title")),
            ("purpose_key", _py_text(f"{operation.id}.purpose")),
            ("limits_key", _py_text(limits_key)),
        ]
        body = "".join(f"        {name}={value},\n" for name, value in values)
        rows.append(f"    OperationView(\n{body}    ),\n")
    table = (
        f"OPERATIONS: tuple[OperationView, ...] = (\n{''.join(rows)})\n"
        if rows
        else "OPERATIONS: tuple[OperationView, ...] = ()\n"
    )
    retired_rows = "".join(
        "    RetiredOperationView(\n"
        f"        id={_py_text(retired.id)},\n"
        f"        replaced_by={_py_text(retired.replaced_by)},\n"
        f"        reason={_py_text(retired.reason)},\n"
        "    ),\n"
        for _, retired in _sorted_retired(declared)
    )
    retired_table = (
        f"RETIRED: tuple[RetiredOperationView, ...] = (\n{retired_rows})\n"
        if retired_rows
        else "RETIRED: tuple[RetiredOperationView, ...] = ()\n"
    )
    return (
        '"""Generated by scripts/generate_capabilities.py from app/capabilities/*/operations.py.\n'
        "\n"
        "DO NOT EDIT — regenerate with `just generate`.\n"
        "\n"
        "The operation registry: one row per declared operation, sorted by\n"
        "owner and name. Operation metadata only.\n"
        '"""\n'
        "\n"
        "from dataclasses import dataclass\n"
        "\n"
        "\n"
        "@dataclass(frozen=True)\n"
        "class OperationView:\n"
        "    id: str\n"
        "    owner: str\n"
        "    binding: str\n"
        "    effects: tuple[str, ...]\n"
        "    version: int\n"
        "    task: str | None\n"
        "    check_target: str | None\n"
        "    prompts: tuple[str, ...]\n"
        "    help: str | None\n"
        "    title_key: str\n"
        "    purpose_key: str\n"
        "    limits_key: str | None\n"
        "\n"
        "\n"
        "@dataclass(frozen=True)\n"
        "class RetiredOperationView:\n"
        "    id: str\n"
        "    replaced_by: str\n"
        "    reason: str\n"
        "\n"
        "\n"
        f"{table}\n"
        f"{retired_table}"
    )


def typescript_operations(declared: Mapping[str, OperationsModule]) -> str:
    """The web-side view: typed rows the screens read by operation ID."""
    operations = _sorted_operations(declared)
    retired = _sorted_retired(declared)
    ids = [operation.id for _, operation in operations]
    id_type = " | ".join(_ts_string(value) for value in ids) if ids else "never"
    effects_union = " | ".join(_ts_string(effect.value) for effect in Effect)
    rows: list[str] = []
    for owner, operation in operations:
        effects = [str(effect) for effect in operation.effects]
        effects_literal = "[" + ", ".join(_ts_string(value) for value in effects) + "]"
        prompts_literal = "[" + ", ".join(_ts_string(value) for value in operation.prompts) + "]"
        limits_key = f"{operation.id}.limits" if operation.limits else None
        rows.append(
            "  {\n"
            f"    id: {_ts_string(operation.id)},\n"
            f"    owner: {_ts_string(owner)},\n"
            f"    binding: {_ts_string(operation.binding)},\n"
            f"    effects: {effects_literal},\n"
            f"    version: {operation.version},\n"
            f"    task: {_ts_text(operation.task)},\n"
            f"    checkTarget: {_ts_text(operation.check_target)},\n"
            f"    prompts: {prompts_literal},\n"
            f"    help: {_ts_text(operation.help)},\n"
            f"    titleKey: {_ts_string(f'{operation.id}.title')},\n"
            f"    purposeKey: {_ts_string(f'{operation.id}.purpose')},\n"
            f"    limitsKey: {_ts_text(limits_key)},\n"
            "  },\n"
        )
    operations_table = (
        f"export const operations = [\n{''.join(rows)}] as const"
        " satisfies ReadonlyArray<Operation>;\n"
        if rows
        else "export const operations = [] as const satisfies ReadonlyArray<Operation>;\n"
    )
    retired_rows = "".join(
        "  {\n"
        f"    id: {_ts_string(retired.id)},\n"
        f"    replacedBy: {_ts_string(retired.replaced_by)},\n"
        f"    reason: {_ts_string(retired.reason)},\n"
        "  },\n"
        for _, retired in retired
    )
    retired_table = (
        f"export const retiredOperations = [\n{retired_rows}] as const"
        " satisfies ReadonlyArray<RetiredOperation>;\n"
        if retired_rows
        else "export const retiredOperations = [] as const"
        " satisfies ReadonlyArray<RetiredOperation>;\n"
    )
    return (
        "// Generated by scripts/generate_capabilities.py from"
        " app/capabilities/*/operations.py — DO NOT EDIT.\n"
        "// The operation registry: one row per declared operation, sorted by\n"
        "// owner and name. Operation metadata only; regenerate with `just generate`.\n"
        "//\n"
        "// as const, no annotation: the binding is checked against the generated\n"
        "// client's operations interface and the text keys against the merged\n"
        "// English catalog; absent links are null, never optional.\n"
        'import type { operations as ApiOperations } from "../api/schema";\n'
        'import { catalogs } from "./catalogs";\n'
        "\n"
        f"export type OperationId = {id_type};\n"
        "\n"
        "export interface Operation {\n"
        "  id: OperationId;\n"
        "  owner: string;\n"
        "  binding: keyof ApiOperations;\n"
        f"  effects: readonly ({effects_union})[];\n"
        "  version: number;\n"
        "  task: string | null;\n"
        "  checkTarget: string | null;\n"
        "  prompts: readonly string[];\n"
        "  help: string | null;\n"
        "  titleKey: keyof typeof catalogs.en;\n"
        "  purposeKey: keyof typeof catalogs.en;\n"
        "  limitsKey: keyof typeof catalogs.en | null;\n"
        "}\n"
        "\n"
        "export interface RetiredOperation {\n"
        "  id: string;\n"
        "  replacedBy: string;\n"
        "  reason: string;\n"
        "}\n"
        "\n"
        f"{operations_table}\n"
        f"{retired_table}"
    )


def scan_recovery(root: Path) -> tuple[tuple[str, str], ...]:
    """The recovery-build convention, discovered from the capability folders.

    The file's presence is the contract — ``app/capabilities/<id>/web/
    <mount>/build.ts`` — and, like the dock scan, discovery reads no
    contents: a module that never exports ``recoveryBundle`` and ``entry``
    is not caught here, it surfaces as a build error at the generated
    import instead of a silently wrong registry row. The folder name is
    the mount the shell serves the build at; two capabilities claiming one
    mount stop generation, naming both.
    """
    mounts: dict[str, str] = {}
    for folder in sorted((root / "app" / "capabilities").iterdir()):
        web = folder / "web"
        if not web.is_dir():
            continue
        for build_dir in sorted(web.iterdir()):
            if not (build_dir.is_dir() and (build_dir / "build.ts").is_file()):
                continue
            mount = build_dir.name
            if mount in mounts:
                raise SystemExit(
                    f"app/capabilities/{folder.name}/web/{mount}/build.ts:"
                    f" the mount /{mount}/ is already claimed by"
                    f" app/capabilities/{mounts[mount]}/web/{mount}/build.ts;"
                    " one mount, one build"
                )
            mounts[mount] = folder.name
    return tuple(sorted((capability, mount) for mount, capability in mounts.items()))


def typescript_recovery(root: Path, order: tuple[str, ...]) -> str:
    """The web-side view: the recovery build registry the shell delivers.

    One row per discovered ``(capability, mount)``. The row carries that
    capability's own bundle builder and entry directory, so what is
    delivered stays composed in the capability while how it is delivered —
    the dev middleware and the release bundle — stays in the shell. The
    module is imported with its explicit ``.ts`` extension, the form the
    native config loader requires of the config's import graph. ``locales``
    is the registry's display order (``registry_locales``) — the order the
    composition read the registry in before the move, whose first entry
    paints the static fallback — not the source-first list.
    """
    imports: list[str] = []
    rows: list[str] = []
    for capability, mount in scan_recovery(root):
        base = f"{_identifier(capability)}_{_identifier(mount)}"
        imports.append(
            f"import {{ recoveryBundle as {base}Build,"
            f" entry as {base}Entry }} from"
            f' "../../../app/capabilities/{capability}/web/{mount}/build.ts";\n'
        )
        rows.append(
            f'  {{ capability: "{capability}", mount: "{mount}",'
            f" entry: {base}Entry, build: {base}Build }},\n"
        )
    table = (
        f"export const recoveryBuilds = [\n{''.join(rows)}] as const"
        if rows
        else "export const recoveryBuilds = [] as const"
    )
    ordered = ", ".join(f'"{locale}"' for locale in order)
    return (
        "// Generated by scripts/generate_capabilities.py from"
        " app/capabilities/*/web/*/build.ts — DO NOT EDIT.\n"
        "// The recovery build registry: one row per capability folder owning\n"
        "// a build.ts — the folder name is the mount the shell serves the\n"
        "// build at. The composition stays in the capability, the delivery\n"
        "// stays in the shell. `locales` is the registry's display order —\n"
        "// the order the composition read the registry in before the move;\n"
        "// its first entry paints the static fallback.\n"
        "\n"
        f"{''.join(imports)}"
        f"export const locales = [{ordered}] as const;\n"
        "\n"
        f"{table};\n"
    )


def typescript_structures(root: Path, loaded: dict[str, dict[str, str]]) -> str:
    """The web-side view: the storyboard structure registry the switcher offers.

    The registry is the storyboard capability's UI contribution, so the
    one rule applies through ``STRUCTURES_OWNER``: rows are emitted only
    while that capability owns a ``web/`` directory. Without it the
    switcher is gone and the table comes out empty; the backend registry
    ``STRUCTURES`` is untouched either way.
    """
    rows = ""
    if STRUCTURES_OWNER in web_ids(root):
        for structure_id in sorted(STRUCTURES):
            title_key = f"storyboard.structure.{structure_id}"
            if title_key not in loaded[SOURCE_LOCALE]:
                raise SystemExit(
                    f"app/capabilities/planning/structures.py: structure {structure_id!r}"
                    f" has no {title_key!r} in the merged {SOURCE_LOCALE} catalog"
                )
        rows = "".join(
            f'  {{ id: "{structure_id}", titleKey: "storyboard.structure.{structure_id}" }},\n'
            for structure_id in sorted(STRUCTURES)
        )
    table = (
        f"export const structures = [\n{rows}] as const"
        if rows
        else "export const structures = [] as const"
    )
    return (
        "// Generated by scripts/generate_capabilities.py from"
        " app/capabilities/planning/structures.py — DO NOT EDIT.\n"
        "// The storyboard structure registry: one row per structure in the\n"
        "// backend registry, sorted — the switcher offers one option per row.\n"
        "// A new structure appears here by existing, with zero switcher edits.\n"
        "//\n"
        "// as const, no annotation: the title keys are checked against the\n"
        "// merged English catalog by the compiler, so a missing i18n key\n"
        "// fails the build.\n"
        'import { catalogs } from "./catalogs";\n'
        "\n"
        f"{table} satisfies ReadonlyArray<{{\n"
        "  id: string;\n"
        "  titleKey: keyof typeof catalogs.en;\n"
        "}>;\n"
    )


def docs_index(
    entries: tuple[Facts, ...],
    known: tuple[str, ...],
    loaded: dict[str, dict[str, str]],
    root: Path,
) -> str:
    """The reader-side view: one row per UI capability per locale.

    The rows come from ``ui_facts``: a capability without a ``web/``
    directory has no row. Every capability with one carries a title key
    the catalogs resolve — ``facts`` raises otherwise — so each row's
    words are the catalog's own.
    """
    entries = ui_facts(entries, root)
    sections: list[str] = []
    for locale in known:
        catalog = loaded[locale]
        capability = catalog["docs.table.capability"]
        path_column = catalog["docs.table.path"]
        nav_column = catalog["docs.table.nav"]
        needs_column = catalog["docs.table.needs"]
        rows = "".join(
            f"| {catalog[_title_key(entry)]} | {entry.path or '—'} | "
            + ("✓" if entry.nav else "—")
            + " | "
            + (", ".join(catalog[f"needs.{need}"] for need in entry.needs) or "—")
            + " |\n"
            for entry in entries
        )
        sections.append(
            f"## {catalog['locale.name']}\n\n"
            f"| {capability} | {path_column} | {nav_column} | {needs_column} |\n"
            "| --- | --- | --- | --- |\n" + rows
        )
    return (
        "<!-- Generated by scripts/generate_capabilities.py from"
        " app/capabilities/*/capability.yaml — DO NOT EDIT. -->\n"
        "<!-- Titles and table words come from the merged catalogs."
        " Regenerate with `just generate`. -->\n"
        "\n"
        "# Narrare — the app's surfaces\n"
        "\n"
        "One row per capability with a UI, from each capability's facts file. Long-form user\n"
        "documentation grows around this index, never inside it.\n"
        "\n" + "\n".join(sections)
    )


def typescript_demos(root: Path) -> str:
    rows: list[str] = []
    for info in KERNEL_DEMOS:
        archive = parse_archive(demo_tree(info.slug))
        rows.append(
            "  { "
            f"slug: {_ts_string(info.slug)}, "
            f"title: {_ts_string(info.title)}, "
            f"titleEn: {_ts_string(info.title_en or info.title)}, "
            f"language: {_ts_string(info.language)}, "
            f"genre: {_ts_string(archive.genre or '')}, "
            f"blurb: {_ts_string(archive.blurb or '')}, "
            f"chapters: {len(archive.chapters)}, "
            f"entities: {len(archive.entities)} "
            "},"
        )
    body = "\n".join(rows)
    return (
        "// Generated by scripts/generate_capabilities.py from"
        " app/kernel/interchange/demos.py and the bundled archives — DO NOT EDIT.\n"
        "// The setup page's demo picker reads this; a demo added to the corpus\n"
        "// appears here on the next `just generate`.\n"
        "\n"
        "export const demos = [\n"
        f"{body}\n"
        "] as const;\n"
    )


def main() -> None:
    """Validate capability inputs and overwrite the nineteen views from the current directory.

    Validation may raise SystemExit; file and parse errors propagate. Parent
    directories are created as needed when writing the views. After writing,
    the operation inventory prints its four groups.
    """
    root = Path(".")
    known = locales(root)
    order = registry_locales(root)
    loaded = catalogs(root, known)
    overlays = overlay_sources(root, known, loaded)
    loaded_facts: tuple[Facts, ...] = facts(root, known, loaded)
    declared = load_operations(root, loaded_facts)
    tasks = task_inventory()
    prompts = prompt_inventory()
    help_ids = _help_inventory(root)
    errors = validate_operations(
        declared,
        tasks=tasks,
        prompt_tasks=prompts,
        help_ids=help_ids,
        catalog_keys={locale: set(catalog) for locale, catalog in loaded.items()},
    )
    if errors:
        raise SystemExit("\n".join(errors))
    outputs: dict[str, str] = {
        "app/generated/capabilities.py": python_registry(loaded_facts),
        "app/generated/operations.py": python_operations(declared),
        "app/generated/locales.py": python_locales(known),
        "web/lib/generated/capabilities.ts": typescript_nav(loaded_facts, root),
        "web/lib/generated/operations.ts": typescript_operations(declared),
        "web/lib/generated/catalogs.ts": typescript_catalogs(root, known, order),
        "web/lib/generated/overlays.ts": typescript_overlays(known, overlays),
        "web/lib/generated/errorCodes.ts": typescript_error_codes(),
        "web/lib/generated/routes.ts": typescript_routes(root),
        "web/lib/generated/workspace.ts": typescript_workspace(root),
        "web/lib/generated/docks.ts": typescript_docks(root),
        "web/lib/generated/settingsPages.ts": typescript_settings_pages(root),
        "web/lib/generated/commands.ts": typescript_commands(root),
        # The registry's display order, not the source-first list: the build's
        # static fallback paint and READER_SOURCE come from the list's first
        # entry, exactly as the shell-side composition read the registry.
        "web/lib/generated/recovery.ts": typescript_recovery(root, order),
        "web/lib/generated/structures.ts": typescript_structures(root, loaded),
        "web/lib/generated/help.ts": typescript_help(root),
        "web/lib/generated/demos.ts": typescript_demos(root),
        "docs/user/INDEX.md": docs_index(loaded_facts, known, loaded, root),
        "docs/user/help-coverage.md": help_coverage(root),
        **lazy_catalog_outputs(root, known),
    }
    for target, content in outputs.items():
        path = root / target
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        print(f"wrote {target}")
    gaps = operation_gaps(declared, tasks, prompts, help_ids)
    print("\nOperation inventory:")
    for heading, entries in (
        ("Described", gaps.described),
        ("Not yet described", gaps.undescribed),
        ("Help topics without an operation", gaps.help_without_operation),
        ("Operations without a help topic", gaps.operations_without_help),
    ):
        print(f"  {heading}:")
        if not entries:
            print("    (none)")
        for entry in entries:
            print(f"    {entry}")


if __name__ == "__main__":
    main()

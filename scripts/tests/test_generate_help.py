"""Tests for the help scan and registry view in scripts/generate_capabilities.py.

The scan is the generator's only read of ``app/capabilities/*/web/help/``,
so every rule it enforces is pinned here: a help directory must carry the
source language, every topic file's frontmatter must parse and agree with
its filename, every body's first heading must equal its frontmatter
title, and every locale directory must be a locale the central
catalog carries. The registry tests pin what ``typescript_help`` emits for
a scanned tree: canonical ids, per-locale lazy ``?raw`` loads, escaped
titles, and the default sort order. The coverage tests pin what
``help_coverage`` emits: the per-topic locale matrix, the alphabetical
capability sections, and that a UI capability shipping no help stops
generation instead of being listed.
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.generate_capabilities import HelpScanError, help_coverage, scan_help, typescript_help


class HelpRootTestCase(unittest.TestCase):
    """One throwaway root per test: central i18n files plus a writing help tree."""

    def _make(self, files: dict[str, str]) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        # locales(root) reads the registry and checks it against the central
        # files' names; the scan never reads their contents.
        i18n = root / "i18n"
        i18n.mkdir()
        for locale in ("en", "de", "fr"):
            (i18n / f"{locale}.json").write_text("{}", encoding="utf-8")
        registry = i18n / "registry" / "locales.json"
        registry.parent.mkdir()
        registry.write_text('{"locales": ["de", "en", "fr"]}\n', encoding="utf-8")
        base = root / "app" / "capabilities" / "writing" / "web" / "help"
        for rel, body in files.items():
            path = base / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")
        return root


class HelpScanTests(HelpRootTestCase):
    """One help directory under app/capabilities/writing, one root per test."""

    def test_help_scan_error_is_system_exit(self):
        # `just generate` stops plainly on a help validation failure: what
        # the scan raises must travel as SystemExit and name its own type.
        root = self._make({})
        (root / "app" / "capabilities" / "writing" / "web" / "help").mkdir(parents=True)
        with self.assertRaises(SystemExit) as raised:
            scan_help(root)
        self.assertIsInstance(raised.exception, HelpScanError)

    def test_empty_help_dir_is_error(self):
        root = self._make({})
        # create the help dir but leave it empty
        (root / "app" / "capabilities" / "writing" / "web" / "help").mkdir(parents=True)
        with self.assertRaises(HelpScanError):
            scan_help(root)

    def test_missing_source_language_is_error(self):
        root = self._make(
            {
                "de/editor.md": "---\ntopic: editor\ntitle: Editor\nsurfaces: [editor]\n---\n"
                "## Editor\n\nbody"
            }
        )
        # only de, no en
        with self.assertRaises(HelpScanError):
            scan_help(root)

    def test_topic_mismatch_is_error(self):
        root = self._make(
            {"en/editor.md": "---\ntopic: other\ntitle: Ed\nsurfaces: []\n---\n## Ed\n\nbody"}
        )
        with self.assertRaises(HelpScanError):
            scan_help(root)

    def test_surfaces_must_be_list_of_strings(self):
        for frontmatter in (
            "---\ntopic: editor\ntitle: Ed\nsurfaces: editor\n---\n## Ed\n\nbody",  # a bare string
            "---\ntopic: editor\ntitle: Ed\nsurfaces: [editor, 3]\n---\n"
            "## Ed\n\nbody",  # a non-string entry
        ):
            with self.subTest(frontmatter=frontmatter):
                root = self._make({"en/editor.md": frontmatter})
                with self.assertRaises(HelpScanError):
                    scan_help(root)

    def test_surfaces_may_be_empty(self):
        root = self._make(
            {"en/editor.md": "---\ntopic: editor\ntitle: Ed\nsurfaces: []\n---\n## Ed\n\nbody"}
        )
        result = scan_help(root)
        self.assertEqual(result[0].topics[0].surfaces, ())

    def test_title_must_be_non_empty_string(self):
        for frontmatter in (
            "---\ntopic: editor\nsurfaces: []\n---\n## Ed\n\nbody",  # title missing
            '---\ntopic: editor\ntitle: ""\nsurfaces: []\n---\n## Ed\n\nbody',  # title empty
        ):
            with self.subTest(frontmatter=frontmatter):
                root = self._make({"en/editor.md": frontmatter})
                with self.assertRaises(HelpScanError):
                    scan_help(root)

    def test_first_heading_must_equal_title(self):
        root = self._make(
            {
                "en/editor.md": (
                    "---\ntopic: editor\ntitle: Ed\nsurfaces: [editor]\n---\n## Other\n\nbody"
                )
            }
        )
        with self.assertRaises(HelpScanError) as raised:
            scan_help(root)
        message = str(raised.exception)
        self.assertIn("editor.md", message)
        self.assertIn("'Other'", message)
        self.assertIn("'Ed'", message)

    def test_first_heading_matching_title_passes(self):
        root = self._make(
            {
                "en/editor.md": (
                    "---\ntopic: editor\ntitle: Ed\nsurfaces: [editor]\n---\n## Ed\n\nbody"
                )
            }
        )
        result = scan_help(root)
        self.assertEqual(result[0].topics[0].locale_data[0].title, "Ed")

    def test_missing_first_heading_is_error(self):
        root = self._make(
            {"en/editor.md": "---\ntopic: editor\ntitle: Ed\nsurfaces: [editor]\n---\nbody"}
        )
        with self.assertRaises(HelpScanError):
            scan_help(root)

    def test_order_must_be_int(self):
        root = self._make(
            {
                "en/editor.md": "---\ntopic: editor\ntitle: Ed\nsurfaces: []\norder: ten\n---\n"
                "## Ed\n\nbody"
            }
        )
        with self.assertRaises(HelpScanError):
            scan_help(root)

    def test_stranger_locale_is_error(self):
        root = self._make(
            {"es/editor.md": "---\ntopic: editor\ntitle: Ed\nsurfaces: []\n---\n## Ed\n\nbody"}
        )
        with self.assertRaises(HelpScanError):
            scan_help(root)

    def test_malformed_frontmatter_is_error(self):
        root = self._make({"en/editor.md": "## Ed\n\nno frontmatter block"})
        with self.assertRaises(HelpScanError):
            scan_help(root)

    def test_valid_minimal_scan(self):
        root = self._make(
            {
                "en/editor.md": "---\ntopic: editor\ntitle: Ed\nsurfaces: [editor]\n---\n"
                "## Ed\n\nbody"
            }
        )
        result = scan_help(root)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].capability, "writing")
        self.assertEqual(result[0].topics[0].slug, "editor")
        self.assertEqual(result[0].topics[0].locales, ("en",))
        self.assertEqual(result[0].topics[0].surfaces, ("editor",))
        self.assertIsNone(result[0].topics[0].order)
        self.assertEqual(result[0].topics[0].locale_data[0].title, "Ed")
        self.assertEqual(result[0].topics[0].locale_data[0].body, "## Ed\n\nbody")

    def test_optional_locale_discovered(self):
        root = self._make(
            {
                "en/editor.md": "---\ntopic: editor\ntitle: Ed\nsurfaces: [editor]\n---\n"
                "## Ed\n\nbody",
                "de/editor.md": "---\ntopic: editor\ntitle: Editor\nsurfaces: [editor]\n---\n"
                "## Editor\n\nbody",
            }
        )
        result = scan_help(root)
        self.assertEqual(sorted(result[0].topics[0].locales), ["de", "en"])
        # en, the source language, leads the tuple
        self.assertEqual(result[0].topics[0].locales, ("en", "de"))
        self.assertEqual(result[0].topics[0].locale_data[1].title, "Editor")

    def test_optional_order_discovered(self):
        root = self._make(
            {
                "en/editor.md": (
                    "---\ntopic: editor\ntitle: Ed\nsurfaces: [editor]\norder: 10\n---\n"
                    "## Ed\n\nbody"
                )
            }
        )
        result = scan_help(root)
        self.assertEqual(result[0].topics[0].order, 10)

    def test_unknown_frontmatter_field_is_error(self):
        root = self._make(
            {
                "en/editor.md": "---\ntopic: editor\ntitle: Ed\nsurfaces: []\norderx: 5\n---\n"
                "## Ed\n\nbody"
            }
        )
        with self.assertRaises(SystemExit):
            scan_help(root)

    def test_stray_file_in_help_root_is_error(self):
        root = self._make(
            {"en/editor.md": "---\ntopic: editor\ntitle: Ed\nsurfaces: []\n---\n## Ed\n\nbody"}
        )
        stray = root / "app" / "capabilities" / "writing" / "web" / "help" / "README.md"
        stray.write_text("stray", encoding="utf-8")
        with self.assertRaises(SystemExit):
            scan_help(root)

    def test_capability_without_help_dir_absent(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "app" / "capabilities" / "writing").mkdir(parents=True)
        self.assertEqual(scan_help(root), ())

    def test_ui_capability_without_en_help_is_error(self):
        # A capability that owns a UI (capability.yaml plus a web/
        # directory) but ships no web/help/en/ topics stops generation,
        # naming the capability and the missing help directory.
        root = self._make({})
        folder = root / "app" / "capabilities" / "writing"
        folder.mkdir(parents=True)
        (folder / "capability.yaml").write_text("id: writing\n", encoding="utf-8")
        (folder / "web").mkdir()
        with self.assertRaises(HelpScanError) as raised:
            scan_help(root)
        self.assertIn("writing", str(raised.exception))
        self.assertIn("web/help/en", str(raised.exception))
        # The registry view refuses on the same fixture: generation stops
        # whichever help view runs first.
        with self.assertRaises(HelpScanError):
            typescript_help(root)

    def test_ui_capability_with_one_en_topic_passes(self):
        root = self._make(
            {
                "en/editor.md": "---\ntopic: editor\ntitle: Ed\nsurfaces: [editor]\n---\n"
                "## Ed\n\nbody"
            }
        )
        folder = root / "app" / "capabilities" / "writing"
        (folder / "capability.yaml").write_text("id: writing\n", encoding="utf-8")
        result = scan_help(root)
        self.assertEqual(result[0].capability, "writing")

    def test_non_ui_capability_without_help_passes(self):
        # No web/ directory: the capability owes no help and is absent.
        root = self._make({})
        folder = root / "app" / "capabilities" / "writing"
        folder.mkdir(parents=True)
        (folder / "capability.yaml").write_text("id: writing\n", encoding="utf-8")
        self.assertEqual(scan_help(root), ())


class TypescriptHelpTests(HelpRootTestCase):
    """The registry view: what typescript_help emits for a scanned help tree."""

    def test_typescript_help_contains_topic(self):
        root = self._make(
            {
                "en/editor.md": (
                    "---\ntopic: editor\ntitle: Ed\nsurfaces: [editor]\norder: 5\n---\n"
                    "## Ed\n\nbody"
                )
            }
        )
        out = typescript_help(root)
        self.assertIn("writing.editor", out)
        self.assertIn("helpFor", out)
        self.assertIn("editor.md?raw", out)
        self.assertIn('surfaces: ["editor"]', out)

    def test_typescript_help_lists_every_locale_with_its_title(self):
        root = self._make(
            {
                "en/editor.md": "---\ntopic: editor\ntitle: Ed\nsurfaces: [editor]\n---\n"
                "## Ed\n\nbody",
                "de/editor.md": "---\ntopic: editor\ntitle: Editor\nsurfaces: [editor]\n---\n"
                "## Editor\n\nbody",
            }
        )
        out = typescript_help(root)
        self.assertIn('"de": { title: "Editor"', out)
        self.assertIn("help/en/editor.md?raw", out)
        self.assertIn("help/de/editor.md?raw", out)

    def test_typescript_help_loads_strip_the_frontmatter(self):
        # The lazy ?raw text still carries the file's YAML frontmatter; the
        # emitted load must strip it (the scan's own split, mirrored), or
        # the metadata renders to the reader as a heading.
        root = self._make(
            {
                "en/editor.md": (
                    "---\ntopic: editor\ntitle: Ed\nsurfaces: [editor]\norder: 5\n---\n"
                    "## Ed\n\nbody"
                )
            }
        )
        out = typescript_help(root)
        self.assertIn("stripFrontmatter(m.default)", out)
        self.assertIn("function stripFrontmatter", out)
        self.assertIn('text.indexOf("\\n---", 3)', out)

    def test_typescript_help_escapes_quotes_and_backslashes_in_titles(self):
        root = self._make(
            {
                "en/editor.md": (
                    '---\ntopic: editor\ntitle: "The \\"Ed\\" \\\\ editor"\n'
                    'surfaces: [editor]\n---\n## The "Ed" \\ editor\n\nbody'
                )
            }
        )
        out = typescript_help(root)
        self.assertIn(r'title: "The \"Ed\" \\ editor"', out)

    def test_typescript_help_order_defaults_to_1000(self):
        root = self._make(
            {
                "en/ordered.md": (
                    "---\ntopic: ordered\ntitle: Or\nsurfaces: [s]\norder: 5\n---\n## Or\n\nbody"
                ),
                "en/plain.md": "---\ntopic: plain\ntitle: Pl\nsurfaces: [s]\n---\n## Pl\n\nbody",
            }
        )
        out = typescript_help(root)
        self.assertIn("order: 5,", out)
        self.assertIn("order: 1000,", out)

    def test_typescript_help_without_help_renders_empty_registry(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "app" / "capabilities" / "writing").mkdir(parents=True)
        out = typescript_help(root)
        self.assertIn("export const helpGroups: readonly HelpGroup[] = [];", out)


class HelpCoverageTests(HelpRootTestCase):
    """The coverage report: what help_coverage emits for a capability tree."""

    def _capability(self, root: Path, name: str) -> None:
        """One capability folder with the capability.yaml that names it and a
        web/ directory: the coverage report counts capabilities that own a UI."""
        folder = root / "app" / "capabilities" / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "capability.yaml").write_text(f"id: {name}\n", encoding="utf-8")
        (folder / "web").mkdir(exist_ok=True)

    def _topic(self, root: Path, capability: str, locale: str, slug: str) -> None:
        """One valid help topic file under a capability's help tree."""
        directory = root / "app" / "capabilities" / capability / "web" / "help" / locale
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"{slug}.md").write_text(
            f"---\ntopic: {slug}\ntitle: {slug}\nsurfaces: [editor]\n---\n## {slug}\n\nbody",
            encoding="utf-8",
        )

    def test_coverage_matches_the_briefs_shape(self):
        root = self._make(
            {
                "en/editor.md": "---\ntopic: editor\ntitle: Ed\nsurfaces: [editor]\n---\n"
                "## Ed\n\nbody"
            }
        )
        self._capability(root, "writing")
        self.assertEqual(
            help_coverage(root),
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
            "\n"
            "## writing\n"
            "\n"
            "| Topic | en | de | fr |\n"
            "| --- | --- | --- | --- |\n"
            "| editor | ✓ | — | — |\n",
        )

    def test_coverage_marks_present_translations(self):
        root = self._make({})
        for locale in ("en", "de", "fr"):
            self._topic(root, "writing", locale, "editor")
        self._capability(root, "writing")
        out = help_coverage(root)
        self.assertIn("| editor | ✓ | ✓ | ✓ |", out)
        # A UI capability without en help stops generation, so no missing
        # section ever closes the report.
        self.assertNotIn("## Capabilities without help", out)

    def test_coverage_orders_capabilities_and_topics_alphabetically(self):
        root = self._make({})
        self._topic(root, "writing", "en", "focus-mode")
        self._topic(root, "writing", "en", "editor")
        self._topic(root, "chat", "en", "dashboard")
        self._capability(root, "writing")
        self._capability(root, "chat")
        out = help_coverage(root)
        self.assertLess(out.index("## chat"), out.index("## writing"))
        self.assertLess(out.index("| editor |"), out.index("| focus-mode |"))

    def test_coverage_without_any_help_is_error(self):
        # Generation stops instead of listing UI capabilities without help:
        # every such capability is named with its missing help directory.
        root = self._make({})
        self._capability(root, "writing")
        self._capability(root, "chat")
        with self.assertRaises(HelpScanError) as raised:
            help_coverage(root)
        message = str(raised.exception)
        self.assertIn("chat", message)
        self.assertIn("writing", message)
        self.assertIn("web/help/en", message)

    def test_coverage_leaves_out_a_capability_without_a_web_directory(self):
        # A capability whose web/ directory is gone owes no help: generation
        # passes and it is absent from the report entirely.
        root = self._make({})
        self._topic(root, "writing", "en", "editor")
        self._capability(root, "writing")
        folder = root / "app" / "capabilities" / "backend_only"
        folder.mkdir(parents=True)
        (folder / "capability.yaml").write_text("id: backend_only\n", encoding="utf-8")
        out = help_coverage(root)
        self.assertIn("## writing", out)
        self.assertNotIn("backend_only", out)
        self.assertNotIn("## Capabilities without help", out)

    def test_coverage_ignores_folders_without_capability_yaml(self):
        # A folder without capability.yaml is not a capability: even owning
        # a web/ directory it owes no help and appears nowhere.
        root = self._make(
            {
                "en/editor.md": "---\ntopic: editor\ntitle: Ed\nsurfaces: [editor]\n---\n"
                "## Ed\n\nbody"
            }
        )
        self._capability(root, "writing")
        stray = root / "app" / "capabilities" / "stray"
        stray.mkdir()
        (stray / "web").mkdir()
        out = help_coverage(root)
        self.assertNotIn("stray", out)


if __name__ == "__main__":
    unittest.main()

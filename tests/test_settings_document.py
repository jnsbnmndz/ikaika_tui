"""Exporting settings as JSON and reading one back."""

import json
import tempfile
import unittest
from pathlib import Path

from company_tui.domain.config import Settings, TemplateSource
from company_tui.domain.settings_document import (
    KIND,
    KNOWN_KINDS,
    SCHEMA,
    read_document,
    write_document,
)
from company_tui.domain.updates import (
    CHANNEL_ANY,
    DEFAULT_API_BASE,
    DEFAULT_ASSET_PATTERN,
    LINUX_X86_64_ASSET_PATTERN,
    MACOS_ARM64_ASSET_PATTERN,
    WINDOWS_ASSET_PATTERN,
    UpdateSource,
)

FULL = Settings(
    workspace_root="~/work",
    bundle_prefix="com.example",
    scripts_root="~/.dti/scripts",
    templates={"python": TemplateSource(url="https://host/py.git", ref="v1.0.0")},
    scripts={"react": TemplateSource(url="https://host/react.git")},
    script_checks={"react": False},
    updates=UpdateSource(
        repository="owner/name",
        api_base="https://host/api/v3",
        channel=CHANNEL_ANY,
        asset_pattern="*.msi",
    ),
)


class TheRoundTrip(unittest.TestCase):
    def test_everything_survives(self):
        restored, problems = read_document(write_document(FULL), Settings())
        self.assertEqual((), problems)
        self.assertEqual(FULL.workspace_root, restored.workspace_root)
        self.assertEqual(FULL.bundle_prefix, restored.bundle_prefix)
        self.assertEqual(FULL.scripts_root, restored.scripts_root)
        self.assertEqual(dict(FULL.templates), dict(restored.templates))
        self.assertEqual(dict(FULL.scripts), dict(restored.scripts))
        self.assertEqual(dict(FULL.script_checks), dict(restored.script_checks))
        self.assertEqual(FULL.updates, restored.updates)

    def test_it_survives_actual_json(self):
        raw = json.dumps(write_document(FULL), indent=2)
        restored, problems = read_document(json.loads(raw), Settings())
        self.assertEqual((), problems)
        self.assertEqual(FULL.updates, restored.updates)

    def test_defaults_are_written_out_rather_than_omitted(self):
        document = write_document(Settings())
        self.assertEqual(DEFAULT_API_BASE, document["updates"]["api_base"])
        self.assertEqual(DEFAULT_ASSET_PATTERN, document["updates"]["asset_pattern"])
        self.assertIn("workspace_root", document["scaffold"])

    def test_it_says_what_it_is(self):
        document = write_document(Settings())
        self.assertEqual(KIND, document["kind"])
        self.assertEqual(SCHEMA, document["schema"])

    def test_a_document_written_under_a_former_name_is_not_complained_about(self):
        for legacy in KNOWN_KINDS:
            with self.subTest(kind=legacy):
                document = write_document(FULL)
                document["kind"] = legacy
                settings, problems = read_document(document, Settings())
                self.assertEqual((), problems)
                self.assertEqual(FULL.bundle_prefix, settings.bundle_prefix)


class ReadingSomethingOdd(unittest.TestCase):
    def test_a_list_is_not_a_settings_document(self):
        settings, problems = read_document([1, 2, 3], FULL)
        self.assertEqual(FULL, settings)
        self.assertEqual(1, len(problems))
        self.assertIn("not a settings document", problems[0])

    def test_a_missing_section_keeps_what_is_already_set(self):
        settings, problems = read_document({"schema": SCHEMA, "kind": KIND}, FULL)
        self.assertEqual(FULL.bundle_prefix, settings.bundle_prefix)
        self.assertEqual(FULL.updates, settings.updates)
        self.assertEqual((), problems)

    def test_a_newer_schema_is_a_warning_and_the_rest_is_still_read(self):
        document = write_document(FULL)
        document["schema"] = SCHEMA + 99
        settings, problems = read_document(document, Settings())
        self.assertEqual(FULL.bundle_prefix, settings.bundle_prefix)
        self.assertTrue(any("schema" in problem for problem in problems))

    def test_the_wrong_kind_is_reported_but_not_fatal(self):
        document = write_document(FULL)
        document["kind"] = "something-else"
        settings, problems = read_document(document, Settings())
        self.assertEqual(FULL.bundle_prefix, settings.bundle_prefix)
        self.assertTrue(any("something-else" in problem for problem in problems))

    def test_a_section_of_the_wrong_type_is_reported_not_swallowed(self):
        for key in ("scaffold", "templates", "scripts", "script_checks", "updates"):
            with self.subTest(key=key):
                document = write_document(FULL)
                document[key] = "not an object"
                _, problems = read_document(document, FULL)
                self.assertTrue(
                    any(key in problem for problem in problems),
                    f"{key} was ignored without saying so: {problems}",
                )

    def test_a_non_boolean_check_is_reported(self):
        document = write_document(FULL)
        document["script_checks"] = {"react": "no"}
        settings, problems = read_document(document, Settings())
        self.assertNotIn("react", settings.script_checks)
        self.assertTrue(any("script_checks.react" in problem for problem in problems))

    def test_a_non_boolean_prerelease_flag_falls_back_and_reports(self):
        document = write_document(FULL)
        document["updates"].pop("channel", None)
        document["updates"]["include_prereleases"] = "yes"
        settings, problems = read_document(document, Settings())
        self.assertFalse(settings.updates.include_prereleases)
        self.assertTrue(any("include_prereleases" in problem for problem in problems))

    def test_a_pin_with_no_url_is_dropped_rather_than_saved_as_empty(self):
        document = write_document(FULL)
        document["templates"]["ghost"] = {"url": "", "ref": "v1"}
        settings, _ = read_document(document, Settings())
        self.assertNotIn("ghost", settings.templates)

    def test_an_empty_value_falls_back_to_the_built_in_default(self):
        document = write_document(FULL)
        document["scaffold"]["workspace_root"] = ""
        settings, _ = read_document(document, Settings())
        self.assertEqual(".", settings.workspace_root)

    def test_check_on_launch_round_trips_and_rejects_non_booleans(self):
        off = Settings(updates=UpdateSource(check_on_launch=False))
        restored, problems = read_document(write_document(off), Settings())
        self.assertEqual((), problems)
        self.assertFalse(restored.updates.check_on_launch)

        document = write_document(Settings())
        document["updates"]["check_on_launch"] = "no"
        restored, problems = read_document(document, Settings())
        self.assertTrue(restored.updates.check_on_launch)
        self.assertTrue(any("check_on_launch" in p for p in problems))

    def test_bad_bundle_prefix_is_rejected_and_keeps_current(self):
        document = write_document(FULL)
        document["scaffold"]["bundle_prefix"] = "Not Valid!"
        restored, problems = read_document(document, FULL)
        self.assertEqual(FULL.bundle_prefix, restored.bundle_prefix)
        self.assertTrue(any("bundle_prefix" in p for p in problems))

    def test_bad_update_repository_and_api_base_are_rejected(self):
        document = write_document(FULL)
        document["updates"]["repository"] = "just-one-segment"
        document["updates"]["api_base"] = "ftp://example.com"
        restored, problems = read_document(document, FULL)
        self.assertEqual(FULL.updates.repository, restored.updates.repository)
        self.assertEqual(FULL.updates.api_base, restored.updates.api_base)
        self.assertTrue(any("updates.repository" in p for p in problems))
        self.assertTrue(any("updates.api_base" in p for p in problems))

    def test_foreign_os_default_asset_pattern_normalizes_to_current_os(self):
        candidates = (
            WINDOWS_ASSET_PATTERN,
            MACOS_ARM64_ASSET_PATTERN,
            LINUX_X86_64_ASSET_PATTERN,
        )
        for foreign in candidates:
            if foreign == DEFAULT_ASSET_PATTERN:
                continue
            with self.subTest(foreign=foreign):
                document = write_document(Settings())
                document["updates"]["asset_pattern"] = foreign
                restored, problems = read_document(document, Settings())
                self.assertEqual((), problems)
                self.assertEqual(DEFAULT_ASSET_PATTERN, restored.updates.asset_pattern)


class ThroughARealFile(unittest.TestCase):
    def test_written_and_read_from_disk(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            path.write_text(
                json.dumps(write_document(FULL), indent=2) + "\n", encoding="utf-8"
            )
            restored, problems = read_document(
                json.loads(path.read_text(encoding="utf-8")), Settings()
            )
        self.assertEqual((), problems)
        self.assertEqual(FULL.updates, restored.updates)
        self.assertEqual(dict(FULL.templates), dict(restored.templates))


if __name__ == "__main__":
    unittest.main()

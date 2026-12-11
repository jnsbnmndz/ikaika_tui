"""Advanced capability defaults, preservation, channel fallback, and reset."""

import asyncio
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from company_tui.capabilities.advanced import (
    API_BASE_KEY,
    ASSET_KEY,
    BROWSER_KEY,
    CHANNEL_KEY,
    CHECK_ON_LAUNCH_KEY,
    INTERACTIVE_KEY,
    REPOSITORY_KEY,
    RESET_KEY,
    SCOPE_KEY,
    TIMED_KEY,
    AdvancedCapability,
)
from company_tui.domain import naming
from company_tui.domain.config import ConfigScope, Settings
from company_tui.domain.layout import DEFAULT_THEME, Layout, Menu, Palette
from company_tui.domain.updates import (
    CHANNEL_ANY,
    CHANNEL_LABELS,
    CHANNEL_OFFICIAL,
    CHANNEL_PRERELEASE,
    DEFAULT_API_BASE,
    DEFAULT_ASSET_PATTERN,
    DEFAULT_REPOSITORY,
    UpdateSource,
)
from company_tui.infrastructure.config import FileConfig


class _StubConsole:
    """Minimal console capturing output lines."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def write(self, text: str = "") -> None:
        self.lines.append(text)


class AdvancedBehavior(unittest.TestCase):
    """Advanced settings keep layout, honor default-on flags, and reset cleanly."""

    def _setup(self, *, create_project: bool = False, create_user: bool = False):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        project = root / "project" / naming.CONFIG_NAME
        user = root / "user" / naming.CONFIG_NAME
        if create_project:
            project.parent.mkdir(parents=True, exist_ok=True)
            project.write_text("", encoding="utf-8")
        if create_user:
            user.parent.mkdir(parents=True, exist_ok=True)
            user.write_text("", encoding="utf-8")
        config = FileConfig(project=project, user=user)
        console = _StubConsole()
        cap = AdvancedCapability(console=console, config=config)
        return cap, config, console

    def test_options_enforce_non_blank_dropdowns_and_default_on_features(self):
        cap, config, _ = self._setup(create_user=True)
        by_key = {o.key: o for o in cap._options(config.settings())}
        self.assertFalse(by_key[SCOPE_KEY].allow_blank)
        self.assertFalse(by_key[CHANNEL_KEY].allow_blank)
        self.assertTrue(by_key[CHECK_ON_LAUNCH_KEY].default)
        self.assertTrue(by_key[INTERACTIVE_KEY].default)
        self.assertTrue(by_key[TIMED_KEY].default)
        self.assertTrue(by_key[BROWSER_KEY].default)
        self.assertTrue(by_key[RESET_KEY].transient)

    def test_channel_named_keeps_fallback_on_blank_string(self):
        self.assertEqual(
            CHANNEL_ANY, AdvancedCapability._channel_named("", fallback=CHANNEL_ANY)
        )
        self.assertEqual(
            CHANNEL_PRERELEASE,
            AdvancedCapability._channel_named("   ", fallback=CHANNEL_PRERELEASE),
        )
        self.assertEqual(
            CHANNEL_OFFICIAL,
            AdvancedCapability._channel_named(CHANNEL_LABELS[CHANNEL_OFFICIAL]),
        )

    def test_save_preserves_layout_and_channel_when_untouched(self):
        cap, config, _ = self._setup(create_user=True)
        seed = Settings(
            workspace_root="~/work",
            bundle_prefix="com.acme",
            updates=UpdateSource(repository="acme/dti", channel=CHANNEL_ANY),
            layout=Layout(
                themes={DEFAULT_THEME: Palette(accent="#445566")},
                menu=Menu(cards_per_row=2),
            ),
        )
        config.save(seed, ConfigScope.USER)

        msg, ok = asyncio.run(
            cap._save(
                {
                    SCOPE_KEY: ConfigScope.USER.value,
                    REPOSITORY_KEY: "acme/dti",
                    CHANNEL_KEY: "",
                    CHECK_ON_LAUNCH_KEY: False,
                    API_BASE_KEY: DEFAULT_API_BASE,
                    ASSET_KEY: DEFAULT_ASSET_PATTERN,
                    INTERACTIVE_KEY: False,
                    TIMED_KEY: True,
                    BROWSER_KEY: False,
                    RESET_KEY: False,
                }
            )
        )
        self.assertTrue(ok, msg)

        reloaded = config.settings()
        self.assertEqual("#445566", reloaded.layout.palette.accent)
        self.assertEqual(2, reloaded.layout.menu.cards_per_row)
        self.assertEqual(CHANNEL_ANY, reloaded.updates.channel)
        self.assertFalse(reloaded.updates.check_on_launch)
        self.assertFalse(reloaded.interactive_lists)
        self.assertTrue(reloaded.timed_prompts)
        self.assertFalse(reloaded.browser_view)

        raw = config.location(ConfigScope.USER).read_text(encoding="utf-8")
        self.assertIn("check_on_launch = false", raw)
        self.assertIn("interactive_lists = false", raw)
        self.assertIn("browser_view = false", raw)
        self.assertNotIn("timed_prompts", raw)

    def test_reset_restores_updates_and_all_feature_toggles_to_defaults(self):
        cap, config, _ = self._setup(create_user=True)
        seed = replace(
            Settings(),
            updates=UpdateSource(
                repository="custom/fork",
                api_base="https://ghe.example/api/v3",
                channel=CHANNEL_ANY,
                asset_pattern="*.custom",
                check_on_launch=False,
            ),
            layout=Layout(themes={DEFAULT_THEME: Palette(accent="#778899")}),
            interactive_lists=False,
            timed_prompts=False,
            browser_view=False,
        )
        config.save(seed, ConfigScope.USER)

        msg, ok = asyncio.run(
            cap._save(
                {
                    SCOPE_KEY: ConfigScope.USER.value,
                    RESET_KEY: True,
                }
            )
        )
        self.assertTrue(ok, msg)

        reloaded = config.settings()
        self.assertEqual(DEFAULT_REPOSITORY, reloaded.updates.repository)
        self.assertEqual(DEFAULT_API_BASE, reloaded.updates.api_base)
        self.assertEqual(CHANNEL_OFFICIAL, reloaded.updates.channel)
        self.assertEqual(DEFAULT_ASSET_PATTERN, reloaded.updates.asset_pattern)
        self.assertTrue(reloaded.updates.check_on_launch)
        self.assertTrue(reloaded.interactive_lists)
        self.assertTrue(reloaded.timed_prompts)
        self.assertTrue(reloaded.browser_view)
        self.assertEqual("#778899", reloaded.layout.palette.accent)

        raw = config.location(ConfigScope.USER).read_text(encoding="utf-8")
        self.assertNotIn("[experimental]", raw)
        self.assertNotIn("check_on_launch", raw)

    def test_saving_to_shadowed_user_scope_prints_warning(self):
        cap, _, console = self._setup(create_project=True, create_user=True)
        _, ok = asyncio.run(
            cap._save(
                {
                    SCOPE_KEY: ConfigScope.USER.value,
                    REPOSITORY_KEY: DEFAULT_REPOSITORY,
                    CHANNEL_KEY: CHANNEL_LABELS[CHANNEL_OFFICIAL],
                    CHECK_ON_LAUNCH_KEY: True,
                    API_BASE_KEY: DEFAULT_API_BASE,
                    ASSET_KEY: DEFAULT_ASSET_PATTERN,
                    INTERACTIVE_KEY: True,
                    TIMED_KEY: True,
                    BROWSER_KEY: True,
                    RESET_KEY: False,
                }
            )
        )
        self.assertTrue(ok)
        self.assertTrue(any("takes precedence" in line for line in console.lines))


if __name__ == "__main__":
    unittest.main()

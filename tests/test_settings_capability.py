"""Settings capability persistence, scope selection, form refresh, and TOML key escaping."""

import asyncio
import tomllib
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from textual.app import App
from textual.widgets import Select

from company_tui.capabilities import app_setup as app_setup_module
from company_tui.capabilities.app_setup import AppSetupCapability
from company_tui.capabilities.builder import BuilderCapability
from company_tui.capabilities.settings import (
    CHECK_KEY,
    FETCH_KEY,
    PREFIX_KEY,
    REF_KEY,
    SCOPE_KEY,
    SCRIPT_REF_KEY,
    SCRIPT_URL_KEY,
    SCRIPTS_ROOT_KEY,
    URL_KEY,
    WORKSPACE_KEY,
    SettingsCapability,
)
from company_tui.domain import naming
from company_tui.domain.config import ConfigScope, Settings, TemplateSource
from company_tui.domain.layout import DEFAULT_THEME, Layout, Menu, Palette
from company_tui.domain.options import Option, OptionKind
from company_tui.domain.script_config import ScriptCatalogue
from company_tui.domain.updates import CHANNEL_ANY, UpdateSource
from company_tui.infrastructure.config import FileConfig, render
from company_tui.infrastructure.filesystem import LocalFileSystem
from company_tui.presentation.run_screen import FieldToggle, RunScreen
from company_tui.presentation.session import RunSession
from company_tui.templates.scripts import _active_scope


class _StubConsole:
    """Minimal console capturing output lines."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def write(self, text: str = "") -> None:
        self.lines.append(text)


class _PackInfo:
    """Minimal info object for a fake template pack."""

    def __init__(self, key: str, name: str) -> None:
        self.key = key
        self.name = name


class _FakePack:
    """Registered template pack stub for SettingsCapability tests."""

    def __init__(self, key: str, name: str) -> None:
        self.info = _PackInfo(key, name)

    def template_source(self) -> TemplateSource:
        return TemplateSource(url="https://example.invalid/default.git")

    def script_source(self) -> TemplateSource:
        return TemplateSource(url="https://example.invalid/scripts.git")

    async def script_status(self) -> ScriptCatalogue:
        return ScriptCatalogue(present=False, location="", installed="", problem="")


class _FakePackRegistry:
    """TemplatePackRegistry stub exposing registered stacks."""

    def __init__(self, *packs: _FakePack) -> None:
        self._packs = packs

    def all(self) -> tuple[_FakePack, ...]:
        return self._packs


class _StubServices:
    """Minimal service bag for `_active_scope` tests."""

    def __init__(self, config: FileConfig) -> None:
        self.config = config


class SettingsPreservation(unittest.TestCase):
    """Saving Settings must never wipe unrelated sections or custom stack keys."""

    def _setup(
        self,
        *,
        create_project: bool = False,
        create_user: bool = False,
        driven: bool = False,
    ):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        project = root / "project" / naming.CONFIG_NAME
        user = root / "user" / naming.CONFIG_NAME
        driven_path = (root / "driven" / naming.CONFIG_NAME) if driven else None
        if create_project:
            project.parent.mkdir(parents=True, exist_ok=True)
            project.write_text("", encoding="utf-8")
        if create_user:
            user.parent.mkdir(parents=True, exist_ok=True)
            user.write_text("", encoding="utf-8")
        if driven_path is not None:
            driven_path.parent.mkdir(parents=True, exist_ok=True)
            driven_path.write_text("", encoding="utf-8")
        config = FileConfig(project=project, user=user, driven=driven_path)
        console = _StubConsole()
        packs = _FakePackRegistry(_FakePack("python", "Python"))
        cap = SettingsCapability(console=console, config=config, pack_registry=packs)
        return cap, config, console

    def test_saving_settings_preserves_updates_layout_experimental_and_custom_packs(self):
        cap, config, _ = self._setup(create_project=True)
        seed = Settings(
            workspace_root="~/start",
            bundle_prefix="com.start",
            scripts_root="~/.dti/scripts",
            templates={
                "custom_stack": TemplateSource(url="https://host/custom.git", ref="v2")
            },
            scripts={
                "custom_stack": TemplateSource(url="https://host/custom-scripts.git")
            },
            script_checks={"custom_stack": False},
            updates=UpdateSource(
                repository="acme/toolbox",
                channel=CHANNEL_ANY,
                check_on_launch=False,
            ),
            layout=Layout(
                themes={DEFAULT_THEME: Palette(accent="#112233")},
                menu=Menu(cards_per_row=2),
            ),
            interactive_lists=False,
            timed_prompts=False,
            browser_view=False,
        )
        config.save(seed, ConfigScope.PROJECT)

        ok_msg, ok = asyncio.run(
            cap._save(
                {
                    SCOPE_KEY: ConfigScope.PROJECT.value,
                    WORKSPACE_KEY: "~/updated",
                    PREFIX_KEY: "com.updated",
                    SCRIPTS_ROOT_KEY: "~/.dti/scripts",
                    f"{URL_KEY}python": "https://host/py.git",
                    f"{REF_KEY}python": "v1",
                    f"{SCRIPT_URL_KEY}python": "",
                    f"{SCRIPT_REF_KEY}python": "",
                    f"{CHECK_KEY}python": True,
                    f"{FETCH_KEY}python": False,
                }
            )
        )
        self.assertTrue(ok, ok_msg)

        reloaded = config.settings()
        self.assertEqual("~/updated", reloaded.workspace_root)
        self.assertEqual("com.updated", reloaded.bundle_prefix)
        self.assertEqual("acme/toolbox", reloaded.updates.repository)
        self.assertEqual(CHANNEL_ANY, reloaded.updates.channel)
        self.assertFalse(reloaded.updates.check_on_launch)
        self.assertEqual("#112233", reloaded.layout.palette.accent)
        self.assertEqual(2, reloaded.layout.menu.cards_per_row)
        self.assertFalse(reloaded.interactive_lists)
        self.assertFalse(reloaded.timed_prompts)
        self.assertFalse(reloaded.browser_view)
        self.assertIn("custom_stack", reloaded.templates)
        self.assertIn("custom_stack", reloaded.scripts)
        self.assertEqual(False, reloaded.script_checks.get("custom_stack"))
        self.assertEqual("https://host/py.git", reloaded.templates["python"].url)

    def test_scope_defaults_to_active_scope_and_forbids_blank(self):
        cap_user, cfg_user, _ = self._setup(create_user=True)
        opts_user = cap_user._options(cfg_user.settings(), {})
        opt_user = next(o for o in opts_user if o.key == SCOPE_KEY)
        self.assertEqual(ConfigScope.USER.value, opt_user.default)
        self.assertFalse(opt_user.allow_blank)

        cap_driven, cfg_driven, _ = self._setup(
            create_project=True, create_user=True, driven=True
        )
        opts_driven = cap_driven._options(cfg_driven.settings(), {})
        opt_driven = next(o for o in opts_driven if o.key == SCOPE_KEY)
        self.assertEqual(ConfigScope.DRIVEN.value, opt_driven.default)

        fetch_opt = next(o for o in opts_user if o.key == f"{FETCH_KEY}python")
        self.assertTrue(fetch_opt.transient)

    def test_saving_to_shadowed_scope_reports_warning(self):
        cap, _, console = self._setup(create_project=True, create_user=True)
        _, ok = asyncio.run(
            cap._save(
                {
                    SCOPE_KEY: ConfigScope.USER.value,
                    WORKSPACE_KEY: ".",
                    PREFIX_KEY: "com.dti",
                    SCRIPTS_ROOT_KEY: "~/.dti/scripts",
                }
            )
        )
        self.assertTrue(ok)
        self.assertTrue(any("takes precedence" in line for line in console.lines))


class TomlKeyQuoting(unittest.TestCase):
    """Stack keys containing dots or spaces must still produce valid TOML."""

    def test_dotted_and_spaced_stack_keys_round_trip(self):
        settings = replace(
            Settings(),
            templates={"my.stack": TemplateSource(url="https://host/a.git", ref="main")},
            scripts={"web app": TemplateSource(url="https://host/b.git")},
            script_checks={"web app": False},
        )
        text = render(settings)
        parsed = tomllib.loads(text)
        self.assertEqual("https://host/a.git", parsed["templates"]["my.stack"]["url"])
        self.assertEqual("https://host/b.git", parsed["scripts"]["web app"]["url"])
        self.assertFalse(parsed["scripts"]["web app"]["check"])


async def _noop_workflow() -> int:
    return 0


class FormSessionAndControls(unittest.IsolatedAsyncioTestCase):
    """RunSession choice blanking, option refresh, and FieldToggle initial state."""

    def test_choice_option_honors_allow_blank(self):
        opts = (
            Option(
                "keep",
                "Keep",
                OptionKind.CHOICE,
                choices=("a", "b"),
                default="a",
                allow_blank=False,
            ),
            Option(
                "blank",
                "Blank",
                OptionKind.CHOICE,
                choices=("a", "b"),
                default="a",
                allow_blank=True,
            ),
        )
        session = RunSession(1, "Test", _noop_workflow)
        session.load("Test", opts)
        self.assertEqual("a", session.values["keep"])
        self.assertEqual("", session.values["blank"])

    def test_refresh_options_updates_info_defaults_and_resets_transient_flags(self):
        initial = (
            Option("active", "Active", OptionKind.INFO, default="user"),
            Option("root", "Root", OptionKind.TEXT, default="~/old"),
            Option("reset", "Reset", OptionKind.BOOLEAN, default=False, transient=True),
        )
        session = RunSession(1, "Test", _noop_workflow)
        session.load("Test", initial)
        session.values["reset"] = True

        refreshed = (
            Option("active", "Active", OptionKind.INFO, default="project"),
            Option("root", "Root", OptionKind.TEXT, default="~/new"),
            Option("reset", "Reset", OptionKind.BOOLEAN, default=False, transient=True),
        )
        changed = session.refresh_options("Test", refreshed)
        self.assertTrue(changed)
        self.assertEqual("project", session.options[0].default)
        self.assertEqual("~/new", session.values["root"])
        self.assertFalse(session.values["reset"])

    async def test_run_screen_initializes_toggle_from_session_value_and_select_non_blank(self):
        opts = (
            Option("flag", "Flag", OptionKind.BOOLEAN, default=True),
            Option(
                "scope",
                "Scope",
                OptionKind.CHOICE,
                choices=("project", "user"),
                default="project",
                allow_blank=False,
            ),
        )
        session = RunSession(1, "Test", _noop_workflow)
        session.load("Test", opts)
        session.values["flag"] = False

        class _TestApp(App):
            pass

        app = _TestApp()
        async with app.run_test() as pilot:
            screen = RunScreen(session)
            await app.push_screen(screen)
            await pilot.pause()
            toggle = screen.query_one("#field-flag", FieldToggle)
            select = screen.query_one("#field-scope", Select)
            self.assertFalse(toggle.value)
            self.assertEqual("project", select.value)
            self.assertFalse(select._allow_blank)


class SiblingCapabilitiesScopeAndRoots(unittest.TestCase):
    """AppSetup, Builder, and Scripts scope/root fixes."""

    def test_app_setup_options_use_active_scope_and_transient_overwrite(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            user = root / "user" / naming.CONFIG_NAME
            user.parent.mkdir(parents=True)
            user.write_text("", encoding="utf-8")
            config = FileConfig(project=root / "absent" / naming.CONFIG_NAME, user=user)
            cap = AppSetupCapability(console=_StubConsole(), config=config)
            by_key = {o.key: o for o in cap._options(config.settings())}
            self.assertFalse(by_key[app_setup_module.ACTION_KEY].allow_blank)
            self.assertFalse(by_key[app_setup_module.SCOPE_KEY].allow_blank)
            self.assertEqual(
                ConfigScope.USER.value, by_key[app_setup_module.SCOPE_KEY].default
            )
            self.assertTrue(by_key[app_setup_module.OVERWRITE_KEY].transient)

    def test_builder_manifest_prefers_driven_root(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            driven_dir = root / "driven"
            driven_dir.mkdir()
            driven_cfg = driven_dir / naming.CONFIG_NAME
            driven_cfg.write_text("", encoding="utf-8")
            manifest = driven_dir / naming.SCRIPT_MANIFEST
            manifest.write_text('{"config": {}}', encoding="utf-8")
            config = FileConfig(
                project=root / "proj" / naming.CONFIG_NAME,
                user=root / "user" / naming.CONFIG_NAME,
                driven=driven_cfg,
            )
            cap = BuilderCapability(
                console=_StubConsole(), config=config, file_system=LocalFileSystem()
            )
            found, _, _ = cap._manifest()
            self.assertEqual(manifest, found)
            self.assertEqual(ConfigScope.DRIVEN, _active_scope(_StubServices(config)))


if __name__ == "__main__":
    unittest.main()

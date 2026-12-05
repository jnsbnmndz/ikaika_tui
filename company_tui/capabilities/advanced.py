"""The settings most people should never need to change."""

from dataclasses import replace

from company_tui.domain.capability import CANCELLED, Capability, CapabilityInfo
from company_tui.domain.config import ConfigPort, ConfigScope, Settings
from company_tui.domain.options import Option, OptionKind, OptionValues
from company_tui.domain.updates import (
    CHANNEL_LABELS,
    CHANNEL_OFFICIAL,
    CHANNELS,
    DEFAULT_API_BASE,
    DEFAULT_ASSET_PATTERN,
    UpdateSource,
)
from company_tui.presentation.ui import Ui

STOPPED_MESSAGE = "Stopped before it finished."
FAILED = 1

SCOPE_KEY = "scope"
REPOSITORY_KEY = "repository"
API_BASE_KEY = "api_base"
CHANNEL_KEY = "channel"
ASSET_KEY = "asset_pattern"
CHECK_ON_LAUNCH_KEY = "check_on_launch"
RESET_KEY = "reset"
INTERACTIVE_KEY = "interactive_lists"
TIMED_KEY = "timed_prompts"
BROWSER_KEY = "browser_view"


class AdvancedCapability(Capability):
    def __init__(self, console: Ui, config: ConfigPort) -> None:
        self._console = console
        self._config = config

    @property
    def info(self) -> CapabilityInfo:
        return CapabilityInfo(
            key="advanced",
            name="Advanced",
            description="Where updates come from, and other rarely-touched settings",
        )

    async def execute(self) -> int:
        while True:
            values = await self._console.open_run_panel(
                "Advanced", self._options(self._config.settings())
            )
            if values is None:
                return CANCELLED

            outcome = await self._console.run_in_panel(self._save(values))
            if outcome is None:
                failure = self._console.panel_failure()
                if await self._console.close_run_panel(
                    failure or STOPPED_MESSAGE, ok=False
                ):
                    continue
                return FAILED if failure else CANCELLED

            message, ok = outcome
            if await self._console.close_run_panel(message, ok=ok):
                continue
            return 0 if ok else FAILED

    def _options(self, settings: Settings) -> tuple[Option, ...]:
        source = settings.updates
        active = self._config.active_location()
        return (
            Option(
                key=SCOPE_KEY,
                label="Save to",
                kind=OptionKind.CHOICE,
                choices=tuple(scope.value for scope in self._config.scopes()),
                default=self._config.active_scope(ConfigScope.USER).value,
                allow_blank=False,
                help=(
                    "Defaults to whichever settings file is currently active. "
                    "user is usually right on a machine with no project file."
                ),
            ),
            Option(
                key="active_file",
                label="Reading now",
                kind=OptionKind.INFO,
                default=str(active) if active else "the built-in defaults",
            ),
            Option(
                key=REPOSITORY_KEY,
                label="Update repository",
                kind=OptionKind.TEXT,
                default=source.repository,
                help="owner/name, not a URL. Empty turns update checking off.",
            ),
            Option(
                key=API_BASE_KEY,
                label="API host",
                kind=OptionKind.TEXT,
                default=source.api_base,
                help=f"The API root. {DEFAULT_API_BASE} unless this is Enterprise.",
            ),
            Option(
                key=CHANNEL_KEY,
                label="Channel",
                kind=OptionKind.CHOICE,
                choices=tuple(CHANNEL_LABELS[name] for name in CHANNELS),
                default=CHANNEL_LABELS[source.channel],
                allow_blank=False,
                help=(
                    "Debug builds are published as prereleases. An installed "
                    "build only ever takes updates from its own line - a debug "
                    "installer cannot replace a release install, it installs "
                    "beside it - so all three settings mean the same thing to "
                    "it. This decides for a copy run from source, which has no "
                    "install to replace."
                ),
            ),
            Option(
                key=ASSET_KEY,
                label="Installer pattern",
                kind=OptionKind.TEXT,
                default=source.asset_pattern,
                help=f"Which asset of a release is the installer. Default {DEFAULT_ASSET_PATTERN}.",
            ),
            Option(
                key=CHECK_ON_LAUNCH_KEY,
                label="Check for updates on launch",
                kind=OptionKind.BOOLEAN,
                default=source.check_on_launch,
                help=(
                    "Ask the release feed once at startup and show a badge in the "
                    "header when a newer build is downloaded and ready."
                ),
            ),
            Option(
                key="releases_url",
                label="Would ask",
                kind=OptionKind.INFO,
                default=source.releases_url if source.configured else "nothing yet",
            ),
            Option(
                key=INTERACTIVE_KEY,
                label="Interactive lists",
                kind=OptionKind.BOOLEAN,
                default=settings.interactive_lists,
                help=(
                    "On by default. Lets a command hand over a list of rows and be told "
                    "which one was picked, instead of re-running with a different argument. "
                    "Commands still opt in with 'interactive': true; off falls back to plain output."
                ),
            ),
            Option(
                key=TIMED_KEY,
                label="Timed prompts",
                kind=OptionKind.BOOLEAN,
                default=settings.timed_prompts,
                help=(
                    "On by default. Lets an interactive list count down to a default "
                    "answer named by the command when nobody is at the keyboard. "
                    "Touching the list stops the countdown; off makes timed lists wait."
                ),
            ),
            Option(
                key=BROWSER_KEY,
                label="Browser view",
                kind=OptionKind.BOOLEAN,
                default=settings.browser_view,
                help=(
                    "On by default. Lets a command declaring 'view': 'browser' open as "
                    "a two-pane browser instead of a form and a terminal. Off, those "
                    "commands run as ordinary scripts."
                ),
            ),
            Option(
                key=RESET_KEY,
                label="Reset these to defaults",
                kind=OptionKind.BOOLEAN,
                default=False,
                transient=True,
                help="Restores the update source and feature toggles to their built-in defaults.",
            ),
        )

    @staticmethod
    def _channel_named(label: str, fallback: str = CHANNEL_OFFICIAL) -> str:
        text = label.strip()
        if not text:
            return fallback
        for name, shown in CHANNEL_LABELS.items():
            if shown == text or name == text:
                return name
        return fallback

    async def _save(self, values: OptionValues) -> tuple[str, bool]:
        current = self._config.settings()

        if values.get(RESET_KEY):
            source = UpdateSource()
            interactive_lists = True
            timed_prompts = True
            browser_view = True
            self._console.write("Reset advanced settings to built-in defaults.")
        else:
            source = UpdateSource(
                repository=str(values.get(REPOSITORY_KEY, "")).strip(),
                api_base=str(values.get(API_BASE_KEY, "")).strip() or DEFAULT_API_BASE,
                channel=self._channel_named(
                    str(values.get(CHANNEL_KEY, "")), current.updates.channel
                ),
                asset_pattern=str(values.get(ASSET_KEY, "")).strip()
                or DEFAULT_ASSET_PATTERN,
                check_on_launch=bool(
                    values.get(CHECK_ON_LAUNCH_KEY, current.updates.check_on_launch)
                ),
            )
            if source.configured and source.problem:
                return (f"That is not a usable update source: {source.problem}.", False)
            interactive_lists = bool(
                values.get(INTERACTIVE_KEY, current.interactive_lists)
            )
            timed_prompts = bool(values.get(TIMED_KEY, current.timed_prompts))
            browser_view = bool(values.get(BROWSER_KEY, current.browser_view))

        scope = self._scope(values)
        settings = replace(
            current,
            updates=source,
            interactive_lists=interactive_lists,
            timed_prompts=timed_prompts,
            browser_view=browser_view,
        )

        self._console.write(f"Writing {self._config.location(scope)}...")
        path = self._config.save(settings, scope)
        active = self._config.active_location()
        if active is not None and active != path:
            self._console.write(
                f"Note: {active} still takes precedence over {path}."
            )

        self._console.write(
            "Interactive lists: " + ("on" if settings.interactive_lists else "off")
        )
        self._console.write(
            "Timed prompts: " + ("on" if settings.timed_prompts else "off")
        )
        self._console.write(
            "Browser view: " + ("on" if settings.browser_view else "off")
        )
        self._console.write(f"Repository: {source.repository or 'not configured'}")
        self._console.write(f"API host: {source.api_base}")
        self._console.write(
            f"Channel: {CHANNEL_LABELS.get(source.channel, source.channel)}"
        )
        self._console.write(f"Installer pattern: {source.asset_pattern}")
        self._console.write(
            "Check on launch: " + ("on" if source.check_on_launch else "off")
        )
        if source.configured:
            self._console.write(f"Would ask: {source.releases_url}")

        return (f"Saved advanced settings to {path}", True)

    def _scope(self, values: OptionValues) -> ConfigScope:
        chosen = str(values.get(SCOPE_KEY, "")).strip()
        fallback = self._config.active_scope(ConfigScope.USER)
        return next(
            (scope for scope in ConfigScope if scope.value == chosen),
            fallback,
        )

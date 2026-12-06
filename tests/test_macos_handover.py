"""macOS update handover, platform-aware update rules, POSIX terminal restore, and script preview."""

import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from company_tui.application.updates import SWEEPABLE
from company_tui.domain.script_config import ScriptAction, command_preview
from company_tui.domain.updates import (
    BUILD_DEBUG,
    BUILD_RELEASE,
    MACOS_ARM64_ASSET_PATTERN,
    MACOS_X86_64_ASSET_PATTERN,
    WINDOWS_ASSET_PATTERN,
    build_kind,
    default_asset_pattern,
    is_installer_file,
)
from company_tui.infrastructure import handover as handover_module
from company_tui.infrastructure import terminal_window
from company_tui.infrastructure.handover import (
    MACOS_SCRIPT,
    MACOS_SCRIPT_NAME,
    MacOSHandover,
    WindowsHandover,
    default_handover,
)


class MacOSHandoverBehavior(unittest.TestCase):
    """Detached POSIX shell waiter for macOS .pkg and .tar.gz installers."""

    def test_script_has_valid_posix_shell_syntax(self):
        if sys.platform == "win32":
            self.skipTest("POSIX sh syntax check runs on Unix hosts")
        with TemporaryDirectory() as folder:
            script = Path(folder) / MACOS_SCRIPT_NAME
            script.write_text(MACOS_SCRIPT, encoding="utf-8")
            result = subprocess.run(
                ["/bin/sh", "-n", str(script)], capture_output=True, text=True
            )
            self.assertEqual(0, result.returncode, result.stderr)

    def test_refuses_non_macos_host(self):
        with TemporaryDirectory() as folder:
            pkg = Path(folder) / "dti-0.4.1-macos-arm64.pkg"
            pkg.write_bytes(b"pkg")
            handover = MacOSHandover(folder=Path(folder))
            with patch.object(handover_module.sys, "platform", "linux"):
                problem = handover.hand_over(pkg)
            self.assertTrue(problem)
            self.assertIn("macOS", problem)

    def test_refuses_missing_installer(self):
        with TemporaryDirectory() as folder:
            missing = Path(folder) / "absent.pkg"
            handover = MacOSHandover(folder=Path(folder))
            with patch.object(handover_module.sys, "platform", "darwin"):
                problem = handover.hand_over(missing)
            self.assertTrue(problem)
            self.assertIn("not where it was downloaded", problem)

    def test_launches_detached_waiter_with_positional_arguments(self):
        with TemporaryDirectory() as folder:
            awkward = Path(folder) / "odd 'dir' $HOME"
            awkward.mkdir()
            pkg = awkward / "dti-0.4.1-macos-arm64.pkg"
            pkg.write_bytes(b"pkg")
            handover = MacOSHandover(folder=Path(folder))
            captured: dict = {}

            def fake_popen(args, **kwargs):
                captured["args"] = args
                captured["kwargs"] = kwargs
                return object()

            with (
                patch.object(handover_module.sys, "platform", "darwin"),
                patch.object(handover_module.subprocess, "Popen", side_effect=fake_popen),
            ):
                problem = handover.hand_over(pkg)

            self.assertEqual("", problem)
            args = captured["args"]
            self.assertEqual("/bin/sh", args[0])
            script_path = Path(args[1])
            self.assertTrue(script_path.is_file())
            self.assertTrue(args[2].isdigit())
            self.assertEqual(str(pkg.resolve()), args[4])
            self.assertTrue(captured["kwargs"].get("start_new_session"))
            self.assertNotIn(str(pkg), script_path.read_text(encoding="utf-8"))

    def test_popen_failure_cleans_up_waiter_script(self):
        with TemporaryDirectory() as folder:
            pkg = Path(folder) / "dti.pkg"
            pkg.write_bytes(b"pkg")
            handover = MacOSHandover(folder=Path(folder))
            with (
                patch.object(handover_module.sys, "platform", "darwin"),
                patch.object(handover_module.subprocess, "Popen", side_effect=OSError("boom")),
            ):
                problem = handover.hand_over(pkg)
            self.assertTrue(problem)
            self.assertIn("could not be started", problem)
            self.assertEqual([pkg], list(Path(folder).iterdir()))

    def test_default_handover_picks_platform_implementation(self):
        with patch.object(handover_module.sys, "platform", "darwin"):
            self.assertIsInstance(default_handover(), MacOSHandover)
        with patch.object(handover_module.sys, "platform", "win32"):
            self.assertIsInstance(default_handover(), WindowsHandover)


class PlatformUpdateRules(unittest.TestCase):
    """Platform-specific asset patterns, installer suffixes, sweep rules, and build kind."""

    def test_default_asset_pattern_matches_os_and_arch(self):
        self.assertEqual(WINDOWS_ASSET_PATTERN, default_asset_pattern("win32", "AMD64"))
        self.assertEqual(MACOS_ARM64_ASSET_PATTERN, default_asset_pattern("darwin", "arm64"))
        self.assertEqual(MACOS_X86_64_ASSET_PATTERN, default_asset_pattern("darwin", "x86_64"))

    def test_is_installer_file_respects_platform(self):
        self.assertTrue(is_installer_file("dti-0.4.1-setup.exe", "win32"))
        self.assertFalse(is_installer_file("dti-0.4.1-macos-arm64.pkg", "win32"))
        self.assertTrue(is_installer_file("dti-0.4.1-macos-arm64.pkg", "darwin"))
        self.assertTrue(is_installer_file("dti-0.4.1-macos-arm64.tar.gz", "darwin"))
        self.assertTrue(is_installer_file("dti-0.4.1-macos-arm64.tgz", "darwin"))
        self.assertFalse(is_installer_file("dti-0.4.1-setup.exe", "darwin"))

    def test_sweepable_includes_macos_archives(self):
        for suffix in (".exe", ".pkg", ".dmg", ".tgz", ".gz", ".part"):
            self.assertIn(suffix, SWEEPABLE)

    def test_build_kind_understands_posix_and_windows_paths(self):
        self.assertEqual(BUILD_DEBUG, build_kind("/Users/me/.local/bin/dti-debug"))
        self.assertEqual(BUILD_RELEASE, build_kind("/Users/me/.local/bin/dti"))
        self.assertEqual(
            BUILD_DEBUG,
            build_kind(r"C:\Users\me\AppData\Local\Programs\dti-debug\dti-debug.exe"),
        )
        self.assertEqual(
            BUILD_RELEASE,
            build_kind(r"C:\Users\me\AppData\Local\Programs\dti\dti.exe"),
        )


class PosixTerminalAndClipboard(unittest.TestCase):
    """POSIX terminal release fallback and macOS pbcopy helper."""

    def test_copy_to_system_clipboard_uses_pbcopy_on_darwin(self):
        calls: list[tuple[tuple[str, ...], str]] = []

        def fake_run(cmd, *, input, text, stdout, stderr, check, shell, timeout):
            calls.append((cmd, input))
            return subprocess.CompletedProcess(cmd, 0)

        with (
            patch.object(terminal_window.sys, "platform", "darwin"),
            patch.object(terminal_window.shutil, "which", return_value="/usr/bin/pbcopy"),
            patch.object(terminal_window.subprocess, "run", side_effect=fake_run),
        ):
            self.assertTrue(terminal_window.copy_to_system_clipboard("hello"))
        self.assertEqual([(("/usr/bin/pbcopy",), "hello")], calls)

    def test_release_terminal_with_posix_mode_restores_termios(self):
        restored: list[list[int]] = []
        with (
            patch.object(terminal_window.sys, "platform", "darwin"),
            patch.object(
                terminal_window,
                "_restore_posix_mode",
                side_effect=lambda _stream, m: restored.append(m),
            ),
        ):
            terminal_window.release_terminal(modes=([1, 2, 3], None))
        self.assertEqual([[1, 2, 3]], restored)


class ScriptCommandPreview(unittest.TestCase):
    """Script command previews pick `./script.sh` or `.\\script.ps1` based on the manifest."""

    def test_posix_script_action_renders_with_dot_slash(self):
        action = ScriptAction(
            section="build",
            key="check",
            after_success=("./script.sh", "check-all"),
        )
        self.assertEqual("./script.sh build/check", command_preview(action, {}))

    def test_windows_script_action_keeps_powershell_prefix(self):
        action = ScriptAction(
            section="build",
            key="check",
            after_success=("pwsh", "-File", "script.ps1", "check-all"),
        )
        self.assertEqual(r".\script.ps1 build/check", command_preview(action, {}))


if __name__ == "__main__":
    unittest.main()

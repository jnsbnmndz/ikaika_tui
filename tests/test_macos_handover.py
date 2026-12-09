"""macOS update handover, platform-aware update rules, POSIX terminal restore, and script preview."""

import os
import shutil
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

REPO_ROOT = Path(__file__).resolve().parent.parent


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


class MacOSInstallerTemplates(unittest.TestCase):
    """Per-user macOS postinstall.sh and uninstall.sh cover all detected shells cleanly."""

    def test_postinstall_and_uninstall_cover_every_available_shell(self):
        if sys.platform == "win32":
            self.skipTest("POSIX installer templates run on Unix hosts")
        with TemporaryDirectory() as folder:
            root = Path(folder)
            fake_home = root / "home"
            fake_home.mkdir()
            store = fake_home / ".dti"
            store.mkdir()
            (store / "dti.toml").write_text("# kept\n", encoding="utf-8")
            (fake_home / ".bash_profile").write_text("# existing\n", encoding="utf-8")
            (fake_home / ".tcshrc").write_text("# existing\n", encoding="utf-8")

            install_dir = fake_home / "Library" / "Application Support" / "dti-debug"
            install_dir.mkdir(parents=True)
            binary = install_dir / "dti-debug"
            binary.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
            binary.chmod(0o755)

            fake_bin = root / "fake_shells"
            fake_bin.mkdir()
            for shell_name in (
                "bash", "zsh", "ksh", "mksh", "csh", "tcsh",
                "fish", "pwsh", "nu", "elvish", "xonsh",
            ):
                stub = fake_bin / shell_name
                stub.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
                stub.chmod(0o755)

            pkg_dir = REPO_ROOT / "scripts" / "mac" / "pkg"
            scripts_dir = root / "scripts"
            scripts_dir.mkdir()
            postinstall = scripts_dir / "postinstall.sh"
            uninstall = install_dir / "uninstall.sh"
            for src, dst in ((pkg_dir / "postinstall.sh", postinstall), (pkg_dir / "uninstall.sh", uninstall)):
                text = src.read_text(encoding="utf-8")
                text = text.replace("__INSTALL_SLUG__", "dti-debug").replace("__COMMAND__", "dti-debug")
                dst.write_text(text, encoding="utf-8")
                dst.chmod(0o755)

            bash_bin = shutil.which("bash") or "/bin/bash"
            env = {
                "HOME": str(fake_home),
                "PATH": f"{fake_bin}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            }

            for _ in range(2):
                res = subprocess.run(
                    [bash_bin, str(postinstall), "pkg", str(fake_home)],
                    env=env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(0, res.returncode, res.stderr)

            expected_files = [
                fake_home / ".profile",
                fake_home / ".zprofile",
                fake_home / ".zshrc",
                fake_home / ".bashrc",
                fake_home / ".bash_profile",
                fake_home / ".kshrc",
                fake_home / ".mkshrc",
                fake_home / ".cshrc",
                fake_home / ".tcshrc",
                fake_home / ".config" / "powershell" / "profile.ps1",
                fake_home / "Library" / "Application Support" / "nushell" / "env.nu",
                fake_home / ".config" / "elvish" / "rc.elv",
                fake_home / ".config" / "xonsh" / "rc.xsh",
            ]
            fish_dropin = fake_home / ".config" / "fish" / "conf.d" / "dti.fish"
            self.assertTrue(fish_dropin.is_file())
            self.assertIn("fish_add_path", fish_dropin.read_text(encoding="utf-8"))
            for profile in expected_files:
                self.assertTrue(profile.is_file(), f"missing {profile}")
                content = profile.read_text(encoding="utf-8")
                self.assertEqual(1, content.count("# >>> dti PATH >>>"), f"bad marker count in {profile}")

            for sh_path, rc in (
                ("/bin/sh", fake_home / ".profile"),
                ("/bin/dash", fake_home / ".profile"),
                ("/bin/bash", fake_home / ".bashrc"),
                ("/bin/zsh", fake_home / ".zshrc"),
                ("/bin/ksh", fake_home / ".kshrc"),
            ):
                if not Path(sh_path).is_file():
                    continue
                probe = subprocess.run(
                    [sh_path, "-c", f'. "{rc}" && command -v dti-debug'],
                    env={"HOME": str(fake_home), "PATH": "/usr/bin:/bin"},
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(0, probe.returncode, f"{sh_path}: {probe.stderr}")
                self.assertEqual(str(fake_home / ".local" / "bin" / "dti-debug"), probe.stdout.strip())

            for csh_path in ("/bin/csh", "/bin/tcsh"):
                if not Path(csh_path).is_file():
                    continue
                probe = subprocess.run(
                    [csh_path, "-f", "-c", f'source "{fake_home / ".cshrc"}" && which dti-debug'],
                    env={"HOME": str(fake_home), "PATH": "/usr/bin:/bin"},
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(0, probe.returncode, f"{csh_path}: {probe.stderr}")
                self.assertEqual(str(fake_home / ".local" / "bin" / "dti-debug"), probe.stdout.strip())

            rem = subprocess.run(
                [bash_bin, str(uninstall)],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(0, rem.returncode, rem.stderr)
            self.assertFalse(fish_dropin.exists())
            for profile in expected_files:
                self.assertNotIn("# >>> dti PATH >>>", profile.read_text(encoding="utf-8"))
            self.assertTrue((store / "dti.toml").is_file())


if __name__ == "__main__":
    unittest.main()

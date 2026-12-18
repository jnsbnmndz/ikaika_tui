"""Linux update handover, platform update rules, Wayland/X11 clipboard, headless browser guard, and installer scripts."""

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from company_tui.capabilities import builder as builder_module
from company_tui.domain.updates import (
    LINUX_ARM64_ASSET_PATTERN,
    LINUX_ASSET_PATTERN,
    LINUX_X86_64_ASSET_PATTERN,
    default_asset_pattern,
    default_installer_filename,
    is_installer_file,
)
from company_tui.infrastructure import handover as handover_module
from company_tui.infrastructure import terminal_window
from company_tui.infrastructure.handover import (
    LINUX_SCRIPT,
    LINUX_SCRIPT_NAME,
    LinuxHandover,
    MacOSHandover,
    WindowsHandover,
    default_handover,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


class LinuxHandoverBehavior(unittest.TestCase):
    """Detached POSIX shell waiter for Linux .tar.gz archives."""

    def test_script_has_valid_posix_shell_syntax(self):
        if sys.platform == "win32":
            self.skipTest("POSIX sh syntax check runs on Unix hosts")
        with TemporaryDirectory() as folder:
            script = Path(folder) / LINUX_SCRIPT_NAME.format(slug="dti", pid=1)
            script.write_text(LINUX_SCRIPT, encoding="utf-8")
            result = subprocess.run(
                ["/bin/sh", "-n", str(script)], capture_output=True, text=True
            )
            self.assertEqual(0, result.returncode, result.stderr)

    def test_refuses_non_linux_host(self):
        with TemporaryDirectory() as folder:
            archive = Path(folder) / "dti-0.4.1-linux-x86_64.tar.gz"
            archive.write_bytes(b"tar")
            handover = LinuxHandover(folder=Path(folder))
            with patch.object(handover_module.sys, "platform", "darwin"):
                problem = handover.hand_over(archive)
            self.assertTrue(problem)
            self.assertIn("Linux", problem)

    def test_refuses_missing_installer(self):
        with TemporaryDirectory() as folder:
            missing = Path(folder) / "absent.tar.gz"
            handover = LinuxHandover(folder=Path(folder))
            with patch.object(handover_module.sys, "platform", "linux"):
                problem = handover.hand_over(missing)
            self.assertTrue(problem)
            self.assertIn("not where it was downloaded", problem)

    def test_refuses_unwritable_system_install_when_frozen(self):
        with TemporaryDirectory() as folder:
            archive = Path(folder) / "dti-0.4.1-linux-x86_64.tar.gz"
            archive.write_bytes(b"tar")
            handover = LinuxHandover(folder=Path(folder))
            with (
                patch.object(handover_module.sys, "platform", "linux"),
                patch.object(handover_module.sys, "frozen", True, create=True),
                patch.object(handover_module.os, "access", return_value=False),
            ):
                problem = handover.hand_over(archive)
            self.assertTrue(problem)
            self.assertIn("system directory", problem)

    def test_launches_detached_waiter_with_positional_arguments(self):
        with TemporaryDirectory() as folder:
            awkward = Path(folder) / "odd 'dir' $HOME"
            awkward.mkdir()
            archive = awkward / "dti-0.4.1-linux-x86_64.tar.gz"
            archive.write_bytes(b"tar")
            handover = LinuxHandover(folder=Path(folder))
            captured: dict = {}

            def fake_popen(args, **kwargs):
                captured["args"] = args
                captured["kwargs"] = kwargs
                return object()

            with (
                patch.object(handover_module.sys, "platform", "linux"),
                patch.object(handover_module.subprocess, "Popen", side_effect=fake_popen),
            ):
                problem = handover.hand_over(archive)

            self.assertEqual("", problem)
            args = captured["args"]
            self.assertEqual("/bin/sh", args[0])
            script_path = Path(args[1])
            self.assertTrue(script_path.is_file())
            self.assertTrue(args[2].isdigit())
            self.assertEqual(str(archive.resolve()), args[4])
            self.assertTrue(captured["kwargs"].get("start_new_session"))
            self.assertNotIn(str(archive), script_path.read_text(encoding="utf-8"))

    def test_popen_failure_cleans_up_waiter_script(self):
        with TemporaryDirectory() as folder:
            archive = Path(folder) / "dti.tar.gz"
            archive.write_bytes(b"tar")
            handover = LinuxHandover(folder=Path(folder))
            with (
                patch.object(handover_module.sys, "platform", "linux"),
                patch.object(handover_module.subprocess, "Popen", side_effect=OSError("boom")),
            ):
                problem = handover.hand_over(archive)
            self.assertTrue(problem)
            self.assertIn("could not be started", problem)
            self.assertEqual([archive], list(Path(folder).iterdir()))

    def test_default_handover_picks_platform_implementation(self):
        with patch.object(handover_module.sys, "platform", "linux"):
            self.assertIsInstance(default_handover(), LinuxHandover)
        with patch.object(handover_module.sys, "platform", "darwin"):
            self.assertIsInstance(default_handover(), MacOSHandover)
        with patch.object(handover_module.sys, "platform", "win32"):
            self.assertIsInstance(default_handover(), WindowsHandover)


class LinuxUpdateRules(unittest.TestCase):
    """Linux release asset patterns, local suffixes, and fallback filenames."""

    def test_default_asset_pattern_matches_linux_arches(self):
        self.assertEqual(LINUX_X86_64_ASSET_PATTERN, default_asset_pattern("linux", "x86_64"))
        self.assertEqual(LINUX_ARM64_ASSET_PATTERN, default_asset_pattern("linux", "aarch64"))
        self.assertEqual(LINUX_ASSET_PATTERN, default_asset_pattern("linux", "riscv64"))

    def test_is_installer_file_on_linux(self):
        self.assertTrue(is_installer_file("dti-0.4.1-linux-x86_64.tar.gz", "linux"))
        self.assertTrue(is_installer_file("dti-0.4.1-linux-x86_64.tgz", "linux"))
        self.assertFalse(is_installer_file("dti-0.4.1-setup.exe", "linux"))
        self.assertFalse(is_installer_file("dti-0.4.1-macos-arm64.pkg", "linux"))

    def test_default_installer_filename_on_linux(self):
        self.assertEqual("update-linux.tar.gz", default_installer_filename("", "linux"))
        self.assertEqual("v1.0.0-linux.tar.gz", default_installer_filename("v1.0.0", "linux"))


class LinuxClipboardAndHeadlessBuilder(unittest.TestCase):
    """Wayland/X11 clipboard fallbacks (DEVNULL pipes) and headless Builder guard."""

    def test_wayland_uses_wl_copy_with_devnull_streams(self):
        calls: list[tuple[tuple[str, ...], str, int, int]] = []

        def fake_run(cmd, *, input, text, stdout, stderr, check, shell, timeout):
            calls.append((cmd, input, stdout, stderr))
            return subprocess.CompletedProcess(cmd, 0)

        with (
            patch.object(terminal_window.sys, "platform", "linux"),
            patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-0"}, clear=True),
            patch.object(
                terminal_window.shutil,
                "which",
                side_effect=lambda name: "/usr/bin/wl-copy" if name == "wl-copy" else None,
            ),
            patch.object(terminal_window.subprocess, "run", side_effect=fake_run),
        ):
            self.assertTrue(terminal_window.copy_to_system_clipboard("hello"))

        self.assertEqual(
            [(("/usr/bin/wl-copy",), "hello", subprocess.DEVNULL, subprocess.DEVNULL)],
            calls,
        )

    def test_x11_falls_back_to_xclip_then_xsel(self):
        calls: list[tuple[str, ...]] = []

        def fake_run(cmd, *, input, text, stdout, stderr, check, shell, timeout):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0)

        with (
            patch.object(terminal_window.sys, "platform", "linux"),
            patch.dict(os.environ, {"DISPLAY": ":0"}, clear=True),
            patch.object(
                terminal_window.shutil,
                "which",
                side_effect=lambda name: "/usr/bin/xclip" if name == "xclip" else None,
            ),
            patch.object(terminal_window.subprocess, "run", side_effect=fake_run),
        ):
            self.assertTrue(terminal_window.copy_to_system_clipboard("hi"))
        self.assertEqual([("/usr/bin/xclip", "-selection", "clipboard")], calls)

        calls.clear()
        with (
            patch.object(terminal_window.sys, "platform", "linux"),
            patch.dict(os.environ, {"DISPLAY": ":0"}, clear=True),
            patch.object(
                terminal_window.shutil,
                "which",
                side_effect=lambda name: "/usr/bin/xsel" if name == "xsel" else None,
            ),
            patch.object(terminal_window.subprocess, "run", side_effect=fake_run),
        ):
            self.assertTrue(terminal_window.copy_to_system_clipboard("hi"))
        self.assertEqual([("/usr/bin/xsel", "--clipboard", "--input")], calls)

    def test_headless_linux_clipboard_returns_false(self):
        with (
            patch.object(terminal_window.sys, "platform", "linux"),
            patch.dict(os.environ, {}, clear=True),
        ):
            self.assertFalse(terminal_window.copy_to_system_clipboard("hi"))

    def test_builder_skips_browser_open_on_headless_linux(self):
        with (
            patch.object(builder_module.sys, "platform", "linux"),
            patch.dict(os.environ, {}, clear=True),
        ):
            self.assertFalse(builder_module._can_open_browser())

        with (
            patch.object(builder_module.sys, "platform", "linux"),
            patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-0"}, clear=True),
        ):
            self.assertTrue(builder_module._can_open_browser())


class LinuxInstallerTemplates(unittest.TestCase):
    """Per-user XDG install.sh and uninstall.sh round-trip safely in a temp HOME."""

    def test_install_and_uninstall_preserve_user_store(self):
        if sys.platform == "win32":
            self.skipTest("POSIX installer templates run on Unix hosts")
        with TemporaryDirectory() as folder:
            root = Path(folder)
            fake_home = root / "home"
            fake_home.mkdir()
            store = fake_home / ".dti"
            store.mkdir()
            (store / "dti.toml").write_text("# kept\n", encoding="utf-8")

            stage = root / "stage"
            stage.mkdir()
            binary = stage / "dti-debug"
            binary.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
            binary.chmod(0o755)

            pkg_dir = REPO_ROOT / "scripts" / "linux" / "pkg"
            for name in ("install.sh", "uninstall.sh"):
                text = (pkg_dir / name).read_text(encoding="utf-8")
                text = text.replace("__INSTALL_SLUG__", "dti-debug").replace(
                    "__COMMAND__", "dti-debug"
                )
                target = stage / name
                target.write_text(text, encoding="utf-8")
                target.chmod(0o755)

            bash_bin = shutil.which("bash") or "/bin/bash"
            env = {"HOME": str(fake_home), "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
            install = subprocess.run(
                [bash_bin, str(stage / "install.sh")],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(0, install.returncode, install.stderr)
            installed_bin = fake_home / ".local" / "share" / "dti-debug" / "dti-debug"
            symlink = fake_home / ".local" / "bin" / "dti-debug"
            self.assertTrue(installed_bin.is_file())
            self.assertTrue(symlink.is_symlink())
            self.assertIn("# >>> dti PATH >>>", (fake_home / ".profile").read_text(encoding="utf-8"))

            uninstall = subprocess.run(
                [bash_bin, str(fake_home / ".local" / "share" / "dti-debug" / "uninstall.sh")],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(0, uninstall.returncode, uninstall.stderr)
            self.assertFalse(symlink.exists())
            self.assertFalse((fake_home / ".local" / "share" / "dti-debug").exists())
            self.assertNotIn(
                "# >>> dti PATH >>>", (fake_home / ".profile").read_text(encoding="utf-8")
            )
            self.assertTrue((store / "dti.toml").is_file())

    def test_install_and_uninstall_cover_every_available_shell(self):
        if sys.platform == "win32":
            self.skipTest("POSIX installer templates run on Unix hosts")
        with TemporaryDirectory() as folder:
            root = Path(folder)
            fake_home = root / "home"
            fake_home.mkdir()
            (fake_home / ".bash_profile").write_text("# existing\n", encoding="utf-8")
            (fake_home / ".tcshrc").write_text("# existing\n", encoding="utf-8")

            fake_bin = root / "fake_shells"
            fake_bin.mkdir()
            for shell_name in (
                "bash", "zsh", "ksh", "mksh", "csh", "tcsh",
                "fish", "pwsh", "nu", "elvish", "xonsh",
            ):
                stub = fake_bin / shell_name
                stub.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
                stub.chmod(0o755)

            stage = root / "stage"
            stage.mkdir()
            binary = stage / "dti-debug"
            binary.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
            binary.chmod(0o755)

            pkg_dir = REPO_ROOT / "scripts" / "linux" / "pkg"
            for name in ("install.sh", "uninstall.sh"):
                text = (pkg_dir / name).read_text(encoding="utf-8")
                text = text.replace("__INSTALL_SLUG__", "dti-debug").replace(
                    "__COMMAND__", "dti-debug"
                )
                target = stage / name
                target.write_text(text, encoding="utf-8")
                target.chmod(0o755)

            bash_bin = shutil.which("bash") or "/bin/bash"
            env = {
                "HOME": str(fake_home),
                "PATH": f"{fake_bin}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            }

            for _ in range(2):
                install = subprocess.run(
                    [bash_bin, str(stage / "install.sh")],
                    env=env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(0, install.returncode, install.stderr)

            expected_files = [
                fake_home / ".profile",
                fake_home / ".bashrc",
                fake_home / ".bash_profile",
                fake_home / ".zprofile",
                fake_home / ".zshrc",
                fake_home / ".kshrc",
                fake_home / ".mkshrc",
                fake_home / ".cshrc",
                fake_home / ".tcshrc",
                fake_home / ".config" / "powershell" / "profile.ps1",
                fake_home / ".config" / "nushell" / "env.nu",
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

            uninstall = subprocess.run(
                [bash_bin, str(fake_home / ".local" / "share" / "dti-debug" / "uninstall.sh")],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(0, uninstall.returncode, uninstall.stderr)
            self.assertFalse(fish_dropin.exists())
            for profile in expected_files:
                self.assertNotIn("# >>> dti PATH >>>", profile.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

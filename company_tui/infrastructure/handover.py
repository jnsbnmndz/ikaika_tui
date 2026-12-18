"""Starting an installer that replaces the program starting it."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from company_tui.domain import naming
from company_tui.domain.updates import HandoverPort

WAIT_TIMEOUT_SECONDS = 120
"""How long the waiter gives this process to exit before running the installer anyway."""

POWERSHELL = "powershell.exe"
"""Windows PowerShell 5.1, which is present on every Windows machine."""

SILENT = "/S"
"""NSIS's silent switch: no wizard, no pages, no clicks."""

SCRIPT = r"""
param(
    [Parameter(Mandatory = $true)][int]    $WaitPid,
    [Parameter(Mandatory = $true)][int]    $Timeout,
    [Parameter(Mandatory = $true)][string] $Installer,
    [string] $Relaunch = '',
    [string] $Log = ''
)

# Defaulted rather than required, so a binding failure cannot be the thing that costs us
# the log. -NonInteractive turns an unbound mandatory parameter into an exit instead of a
# prompt, and an exit before the first line is written is exactly the invisible failure
# this script exists to end.
if (-not $Log) { $Log = [IO.Path]::ChangeExtension($PSCommandPath, '.log') }

function Note($text) {
    $stamp = [DateTime]::UtcNow.ToString('yyyy-MM-dd HH:mm:ss')
    "$stamp  $text" | Out-File -LiteralPath $Log -Append -Encoding utf8
}

$installed = $false
try {
    Note "waiting up to $Timeout s for process $WaitPid to exit"
    # Already gone is the good case and not an error here: the app may well have exited
    # between arming this and the script getting round to looking.
    try {
        Wait-Process -Id $WaitPid -Timeout $Timeout -ErrorAction Stop
        Note "process $WaitPid has exited"
    } catch {
        Note "not waited for: $($_.Exception.Message)"
    }

    # The two failures the old one-liner could not tell apart. A throw here means the
    # installer never ran at all; a non-zero code means it ran and refused. Both end up
    # visible, but only one of them is NSIS's to explain.
    Note "running: $Installer /S"
    $code = $null
    try {
        $run = Start-Process -FilePath $Installer -ArgumentList '/S' -Wait -PassThru -ErrorAction Stop
        $code = $run.ExitCode
        Note "the installer exited with $code"
    } catch {
        Note "the installer could not be started: $($_.Exception.Message)"
    }

    if ($code -eq 0) {
        $installed = $true
    } else {
        # A SILENT FAILURE IS THE ONE THING WORSE THAN A WIZARD. Silent means the user
        # sees the app close and nothing come back, with no idea why - so run it AGAIN,
        # visibly, and let its own error dialog do the explaining.
        Note 'running it again without /S so it can report the failure itself'
        Start-Process -FilePath $Installer -ErrorAction SilentlyContinue
    }

    # Only after a successful install, and only for a frozen build. The path is the old
    # process's own executable, which is the right one by construction: the installer
    # replaces the directory it lives in, so the same path is the new version.
    if ($installed -and $Relaunch) {
        Note "starting $Relaunch"
        Start-Process -FilePath $Relaunch -ErrorAction SilentlyContinue
    }
} catch {
    Note "the handover itself failed: $($_.Exception.Message)"
} finally {
    # The log goes only when there is nothing in it worth reading. On any failure it
    # stays, because by now the app it belonged to is gone and this is the only account
    # of what happened. PowerShell has already parsed the whole script, so removing the
    # file it is running from is allowed.
    if ($installed) { Remove-Item -LiteralPath $Log -Force -ErrorAction SilentlyContinue }
    Remove-Item -LiteralPath $PSCommandPath -Force -ErrorAction SilentlyContinue
}
"""
"""The waiter, as a script rather than as a command line."""

SCRIPT_NAME = "{slug}-update-{pid}.ps1"
"""Named after the app and this pid, in %TEMP%."""

MACOS_SCRIPT = r"""#!/bin/sh
set -u

WAIT_PID="$1"
TIMEOUT="$2"
INSTALLER="$3"
RELAUNCH="${4:-}"
LOG="${5:-}"
SCRIPT_SELF="$0"

if [ -z "$LOG" ]; then
    LOG="${SCRIPT_SELF%.sh}.log"
fi

note() {
    printf '%s  %s\n' "$(date -u '+%Y-%m-%d %H:%M:%S')" "$1" >> "$LOG"
}

installed=0
cleanup() {
    if [ "$installed" -eq 1 ]; then
        rm -f "$LOG" 2>/dev/null || true
    fi
    rm -f "$SCRIPT_SELF" 2>/dev/null || true
}
trap cleanup EXIT

note "waiting up to ${TIMEOUT}s for process ${WAIT_PID} to exit"
waited=0
while kill -0 "$WAIT_PID" 2>/dev/null; do
    if [ "$waited" -ge "$TIMEOUT" ]; then
        note "timed out waiting for process ${WAIT_PID}"
        break
    fi
    sleep 1
    waited=$((waited + 1))
done
note "process ${WAIT_PID} is gone (waited ${waited}s)"

case "$INSTALLER" in
    *.pkg)
        note "running: /usr/sbin/installer -pkg $INSTALLER -target CurrentUserHomeDirectory"
        if /usr/sbin/installer -pkg "$INSTALLER" -target CurrentUserHomeDirectory >> "$LOG" 2>&1; then
            installed=1
            note "installer succeeded"
        else
            code=$?
            note "installer exited with ${code}; opening visibly"
            /usr/bin/open "$INSTALLER" >/dev/null 2>&1 || true
        fi
        ;;
    *.tar.gz|*.tgz)
        slug="dti"
        case "$INSTALLER" in
            *-released*) slug="dti" ;;
            *)
                case "$RELAUNCH" in
                    *dti-debug*) slug="dti-debug" ;;
                esac
                ;;
        esac
        dest_root="${HOME}/Library/Application Support/${slug}"
        staging="$(mktemp -d "${TMPDIR:-/tmp}/${slug}-stage.XXXXXX")"
        note "extracting $INSTALLER into $staging for $dest_root"
        if /usr/bin/tar -xzf "$INSTALLER" -C "$staging" >> "$LOG" 2>&1; then
            inner="$(find "$staging" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
            if [ -n "$inner" ]; then
                mkdir -p "$(dirname "$dest_root")"
                rm -rf "${dest_root}.old" 2>/dev/null || true
                if [ -d "$dest_root" ]; then
                    mv "$dest_root" "${dest_root}.old"
                fi
                if mv "$inner" "$dest_root"; then
                    if [ "$slug" = "dti-debug" ] && [ -f "$dest_root/dti" ] && [ ! -f "$dest_root/dti-debug" ]; then
                        mv "$dest_root/dti" "$dest_root/dti-debug"
                    fi
                    mkdir -p "${HOME}/.local/bin"
                    ln -sf "$dest_root/$slug" "${HOME}/.local/bin/$slug"
                    rm -rf "${dest_root}.old" 2>/dev/null || true
                    installed=1
                    note "archive install succeeded"
                else
                    if [ -d "${dest_root}.old" ]; then
                        mv "${dest_root}.old" "$dest_root"
                    fi
                    note "failed moving staged bundle into $dest_root"
                fi
            else
                note "archive contained no top-level directory"
            fi
        else
            note "tar extraction failed"
        fi
        rm -rf "$staging" 2>/dev/null || true
        ;;
    *)
        note "unsupported installer type: $INSTALLER"
        /usr/bin/open "$INSTALLER" >/dev/null 2>&1 || true
        ;;
esac

if [ "$installed" -eq 1 ] && [ -n "$RELAUNCH" ] && [ -x "$RELAUNCH" ]; then
    note "relaunching $RELAUNCH"
    /usr/bin/osascript -e 'on run argv' -e 'tell application "Terminal" to do script (quoted form of item 1 of argv)' -e 'end run' "$RELAUNCH" >/dev/null 2>&1 || true
fi
"""
"""POSIX waiter script for macOS per-user installer handover."""

MACOS_SCRIPT_NAME = "{slug}-update-{pid}.sh"
"""Named after the app and this pid, in $TMPDIR."""

LINUX_SCRIPT = r"""#!/bin/sh
set -u

WAIT_PID="$1"
TIMEOUT="$2"
INSTALLER="$3"
RELAUNCH="${4:-}"
LOG="${5:-}"
SCRIPT_SELF="$0"

if [ -z "$LOG" ]; then
    LOG="${SCRIPT_SELF%.sh}.log"
fi

note() {
    printf '%s  %s\n' "$(date -u '+%Y-%m-%d %H:%M:%S')" "$1" >> "$LOG"
}

installed=0
cleanup() {
    if [ "$installed" -eq 1 ]; then
        rm -f "$LOG" 2>/dev/null || true
    fi
    rm -f "$SCRIPT_SELF" 2>/dev/null || true
}
trap cleanup EXIT

note "waiting up to ${TIMEOUT}s for process ${WAIT_PID} to exit"
waited=0
while kill -0 "$WAIT_PID" 2>/dev/null; do
    if [ "$waited" -ge "$TIMEOUT" ]; then
        note "timed out waiting for process ${WAIT_PID}"
        break
    fi
    sleep 1
    waited=$((waited + 1))
done
note "process ${WAIT_PID} is gone (waited ${waited}s)"

case "$INSTALLER" in
    *.tar.gz|*.tgz)
        slug="dti"
        case "$INSTALLER" in
            *-released*) slug="dti" ;;
            *)
                case "$RELAUNCH" in
                    *dti-debug*) slug="dti-debug" ;;
                esac
                ;;
        esac
        data_home="${XDG_DATA_HOME:-${HOME}/.local/share}"
        dest_root="${data_home}/${slug}"
        staging="$(mktemp -d "${TMPDIR:-/tmp}/${slug}-stage.XXXXXX")"
        note "extracting $INSTALLER into $staging for $dest_root"
        if tar -xzf "$INSTALLER" -C "$staging" >> "$LOG" 2>&1; then
            inner="$(find "$staging" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
            if [ -n "$inner" ]; then
                mkdir -p "$data_home"
                rm -rf "${dest_root}.old" 2>/dev/null || true
                if [ -d "$dest_root" ]; then
                    mv "$dest_root" "${dest_root}.old"
                fi
                if mv "$inner" "$dest_root"; then
                    if [ "$slug" = "dti-debug" ] && [ -f "$dest_root/dti" ] && [ ! -f "$dest_root/dti-debug" ]; then
                        mv "$dest_root/dti" "$dest_root/dti-debug"
                    fi
                    chmod 755 "$dest_root/$slug" 2>/dev/null || true
                    mkdir -p "${HOME}/.local/bin"
                    ln -sf "$dest_root/$slug" "${HOME}/.local/bin/$slug"
                    rm -rf "${dest_root}.old" 2>/dev/null || true
                    installed=1
                    note "archive install succeeded"
                else
                    if [ -d "${dest_root}.old" ]; then
                        mv "${dest_root}.old" "$dest_root"
                    fi
                    note "failed moving staged bundle into $dest_root"
                fi
            else
                note "archive contained no top-level directory"
            fi
        else
            note "tar extraction failed"
        fi
        rm -rf "$staging" 2>/dev/null || true
        ;;
    *)
        note "unsupported installer type: $INSTALLER"
        ;;
esac
"""
"""POSIX waiter script for Linux per-user archive handover."""

LINUX_SCRIPT_NAME = "{slug}-update-{pid}.sh"
"""Named after the app and this pid, in $TMPDIR."""

NOT_WINDOWS = "handing over to an installer is Windows-only"
NOT_MACOS = "handing over to a macOS installer requires macOS"
NOT_LINUX = "handing over to a Linux installer requires Linux"
SYSTEM_INSTALL = (
    "this build is installed in a system directory - update it with dpkg/apt "
    "or reinstall per-user"
)
NO_INSTALLER = "the installer is not where it was downloaded to"
NO_SCRIPT = "the update script could not be written: {error}"
NOT_STARTED = "the installer could not be started: {error}"


class WindowsHandover(HandoverPort):
    """`HandoverPort` over a detached PowerShell waiter written at runtime."""

    def __init__(self, timeout: int = WAIT_TIMEOUT_SECONDS, folder: Path | None = None) -> None:
        self._timeout = timeout
        self._folder = folder

    def hand_over(self, installer: Path) -> str:
        if os.name != "nt":
            return NOT_WINDOWS
        if not installer.is_file():
            return NO_INSTALLER

        try:
            script = self._write_script()
        except OSError as error:
            return NO_SCRIPT.format(error=error)

        try:
            subprocess.Popen(
                self._argv(script, installer),
                creationflags=(
                    subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
                    | subprocess.CREATE_NEW_PROCESS_GROUP
                ),
                close_fds=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as error:
            script.unlink(missing_ok=True)
            return NOT_STARTED.format(error=error)
        return ""

    def _write_script(self) -> Path:
        folder = self._folder or Path(tempfile.gettempdir())
        folder.mkdir(parents=True, exist_ok=True)
        script = folder / SCRIPT_NAME.format(slug=naming.APP_SLUG, pid=os.getpid())
        script.write_text(SCRIPT, encoding="utf-8-sig")
        return script

    def _argv(self, script: Path, installer: Path) -> list[str]:
        argv = [
            POWERSHELL,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-WindowStyle",
            "Hidden",
            "-File",
            str(script),
            "-WaitPid",
            str(os.getpid()),
            "-Timeout",
            str(self._timeout),
            "-Installer",
            str(installer.resolve()),
        ]
        if getattr(sys, "frozen", False):
            argv += ["-Relaunch", str(Path(sys.executable).resolve())]
        return argv


class MacOSHandover(HandoverPort):
    """`HandoverPort` over a detached POSIX shell waiter written at runtime."""

    def __init__(
        self, timeout: int = WAIT_TIMEOUT_SECONDS, folder: Path | None = None
    ) -> None:
        self._timeout = timeout
        self._folder = folder

    def hand_over(self, installer: Path) -> str:
        if sys.platform != "darwin":
            return NOT_MACOS
        if not installer.is_file():
            return NO_INSTALLER

        try:
            script = self._write_script()
        except OSError as error:
            return NO_SCRIPT.format(error=error)

        try:
            subprocess.Popen(
                self._argv(script, installer),
                start_new_session=True,
                close_fds=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as error:
            script.unlink(missing_ok=True)
            return NOT_STARTED.format(error=error)
        return ""

    def _write_script(self) -> Path:
        folder = self._folder or Path(tempfile.gettempdir())
        folder.mkdir(parents=True, exist_ok=True)
        script = folder / MACOS_SCRIPT_NAME.format(slug=naming.APP_SLUG, pid=os.getpid())
        script.write_text(MACOS_SCRIPT, encoding="utf-8")
        script.chmod(0o700)
        return script

    def _argv(self, script: Path, installer: Path) -> list[str]:
        relaunch = (
            str(Path(sys.executable).resolve())
            if getattr(sys, "frozen", False)
            else ""
        )
        return [
            "/bin/sh",
            str(script),
            str(os.getpid()),
            str(self._timeout),
            str(installer.resolve()),
            relaunch,
        ]


class LinuxHandover(HandoverPort):
    """`HandoverPort` over a detached POSIX shell waiter for Linux archives."""

    def __init__(
        self, timeout: int = WAIT_TIMEOUT_SECONDS, folder: Path | None = None
    ) -> None:
        self._timeout = timeout
        self._folder = folder

    def hand_over(self, installer: Path) -> str:
        if not sys.platform.startswith("linux"):
            return NOT_LINUX
        if not installer.is_file():
            return NO_INSTALLER
        if getattr(sys, "frozen", False):
            install_dir = Path(sys.executable).resolve().parent
            if not os.access(install_dir, os.W_OK):
                return SYSTEM_INSTALL

        try:
            script = self._write_script()
        except OSError as error:
            return NO_SCRIPT.format(error=error)

        try:
            subprocess.Popen(
                self._argv(script, installer),
                start_new_session=True,
                close_fds=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as error:
            script.unlink(missing_ok=True)
            return NOT_STARTED.format(error=error)
        return ""

    def _write_script(self) -> Path:
        folder = self._folder or Path(tempfile.gettempdir())
        folder.mkdir(parents=True, exist_ok=True)
        script = folder / LINUX_SCRIPT_NAME.format(slug=naming.APP_SLUG, pid=os.getpid())
        script.write_text(LINUX_SCRIPT, encoding="utf-8")
        script.chmod(0o700)
        return script

    def _argv(self, script: Path, installer: Path) -> list[str]:
        relaunch = (
            str(Path(sys.executable).resolve())
            if getattr(sys, "frozen", False)
            else ""
        )
        return [
            "/bin/sh",
            str(script),
            str(os.getpid()),
            str(self._timeout),
            str(installer.resolve()),
            relaunch,
        ]


def default_handover() -> HandoverPort:
    """The handover adapter for the operating system this process runs on."""
    if sys.platform == "darwin":
        return MacOSHandover()
    if sys.platform.startswith("linux"):
        return LinuxHandover()
    return WindowsHandover()

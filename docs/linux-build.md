# Linux Build, Runtime Parity & Packaging

> **Scope:** Planning and engineering specification for running, freezing, packaging, self-updating, and releasing DTI natively on Linux (`x86_64` and `arm64`/`aarch64`).
>
> **Status:** Draft plan — no Linux implementation files modified yet. Follow `CLAUDE.md`, `docs/decisions/`, and `docs/pitfalls.md` when executing each phase.

---

## Table of Contents

1. [Plan](#1-plan)
2. [Findings](#2-findings)
   - [2.1 Linux Gaps in the Current Codebase](#21-linux-gaps-in-the-current-codebase)
   - [2.2 Linux-Specific Packaging & Runtime Constraints](#22-linux-specific-packaging--runtime-constraints)
   - [2.3 Existing POSIX Infrastructure We Already Have](#23-existing-posix-infrastructure-we-already-have)
3. [Implementation](#3-implementation)
   - [3.1 Phase 1 — Linux Runtime Parity (Updates, Handover, Clipboard, Headless Safety)](#31-phase-1--linux-runtime-parity-updates-handover-clipboard-headless-safety)
   - [3.2 Phase 2 — Unified `./script.sh` Dispatcher & `scripts/linux/` Pipeline](#32-phase-2--unified-scriptsh-dispatcher--scriptslinux-pipeline)
   - [3.3 Phase 3 — GitHub Actions CI & Release Pipeline (`ubuntu-22.04`)](#33-phase-3--github-actions-ci--release-pipeline-ubuntu-2204)
   - [3.4 Phase 4 — Tests, Decisions & Documentation Sync](#34-phase-4--tests-decisions--documentation-sync)
4. [Build Processes (Linux Local & CI)](#4-build-processes-linux-local--ci)
   - [4.1 One-Shot Local Dev Setup (`./script.sh setup-dev-env`)](#41-one-shot-local-dev-setup-scriptsh-setup-dev-env)
   - [4.2 Local Build Pipeline (`./script.sh`)](#42-local-build-pipeline-scriptsh)
   - [4.3 Install Layout & Release/Debug Isolation (XDG Compliant)](#43-install-layout--releasedebug-isolation-xdg-compliant)
   - [4.4 Packaging Formats (`.tar.gz` Primary + Optional `.deb` & Checksums)](#44-packaging-formats-targz-primary--optional-deb--checksums)
   - [4.5 `glibc` Portability, OpenSSL Certs & Integrity Verification](#45-glibc-portability-openssl-certs--integrity-verification)
   - [4.6 In-App Self-Update Handover on Linux](#46-in-app-self-update-handover-on-linux)
   - [4.7 Benchmarking & Release Workflow (GitHub Actions)](#47-benchmarking--release-workflow-github-actions)
   - [4.8 Pre-Release Verification Checklist](#48-pre-release-verification-checklist)
5. [Open Decisions](#5-open-decisions)

---

## 1. Plan

### Goal

Bring Linux (`x86_64` and `arm64`/`aarch64`, including native desktop distros, headless servers/containers, and WSL2) to full parity with Windows and macOS:

1. **Zero-root per-user installs & upgrades** using XDG paths (`~/.local/share/dti` + `~/.local/bin/dti`) with release/debug isolation (`dti` vs `dti-debug`), sharing `~/.dti`.
2. **One-shot developer environment setup** (`./script.sh setup-dev-env`) across major distros without hardcoding a single distro package manager.
3. **Full runtime parity:** Linux release asset globs, `LinuxHandover` atomic self-updates, Wayland/X11 system clipboard fallback, headless-safe browser launch in Builder, and POSIX `termios` terminal restore.
4. **Portable frozen binaries & CI gates:** `ubuntu-22.04` (older `glibc`) PyInstaller freezes, per-user `.tar.gz` bundles with `install.sh`/`uninstall.sh`, optional `.deb` packages, `SHA256SUMS`, and GitHub Actions `check-linux` + `release-linux` jobs.

### Phased Rollout

| Phase | Scope | Exit Gate |
|---|---|---|
| **Phase 1** | Linux runtime parity: `domain/updates.py` Linux patterns/suffixes, `LinuxHandover` + `default_handover()`, Wayland/X11 clipboard helper, headless Builder guard, `SWEEPABLE` update | All existing tests + new `tests/test_linux_handover.py` pass on macOS, Linux, and Windows |
| **Phase 2** | OS-dispatching `./script.sh` (`Darwin` -> `scripts/mac/`, `Linux` -> `scripts/linux/`) and full `scripts/linux/` toolchain (`setup-dev-env`, `check-all`, `build-app`, `build-installer`, `benchmark`, `pkg/` templates) | `bash -n` clean; `./script.sh setup-dev-env`, `./script.sh check-all --build`, and `./script.sh build-installer` pass on Linux |
| **Phase 3** | GitHub Actions: add `check-linux` to `.github/workflows/check.yml` and `release-linux` to `.github/workflows/release.yml` (targeting `ubuntu-22.04`, optional `arm64` leg) | Workflow guards pass; CI rehearsal produces `dti-*-linux-*.tar.gz` and `SHA256SUMS` |
| **Phase 4** | Tests (`test_linux_handover.py` + `test_settings_document.py` cross-OS pattern normalization), ADR `0009-linux-build-and-packaging.md`, amend ADR `0004`, update `docs/pitfalls.md`, `CLAUDE.md`, `README.md` | Full gate (`check-all`, `company_tui check`, `ruff`) green across Windows, macOS, and Linux |

---

## 2. Findings

### 2.1 Linux Gaps in the Current Codebase

Every gap below was verified directly against the current repository state on `feat/mac-build`:

| ID | File & Location | Current Behavior on Linux | Required Fix |
|---|---|---|---|
| **L-01** | `company_tui/domain/updates.py:38-78` | `default_asset_pattern()`, `installer_suffixes()`, and `default_installer_filename()` only branch on `"darwin"` and fall through to Windows (`"*-setup*.exe"`, `(".exe",)`, `"{prefix}-setup.exe"`). | Add `LINUX_X86_64_ASSET_PATTERN` (`"*-linux-x86_64*.tar.gz"`), `LINUX_ARM64_ASSET_PATTERN` (`"*-linux-arm64*.tar.gz"`), `LINUX_ASSET_PATTERN` (`"*-linux*.tar.gz"`), `LINUX_INSTALLER_SUFFIXES = (".tar.gz", ".tgz")`, and `"{prefix}-linux.tar.gz"`. Register all Linux patterns in `KNOWN_DEFAULT_ASSET_PATTERNS` so cross-OS settings imports normalize automatically. |
| **L-02** | `company_tui/infrastructure/handover.py:293-346` | `default_handover()` returns `MacOSHandover()` on `darwin` and falls through to `WindowsHandover()` on everything else — on Linux, `hand_over()` fails with `"installing updates only runs on Windows"`. | Add `LinuxHandover(HandoverPort)` using a detached `/bin/sh` waiter (`start_new_session=True`, positional arguments, `kill -0` loop, atomic swap into `${XDG_DATA_HOME:-$HOME/.local/share}/{dti,dti-debug}`, `~/.local/bin` symlink refresh, rollback on failure, log kept on error / removed on success). Update `default_handover()` to check `sys.platform.startswith("linux")`. |
| **L-03** | `company_tui/infrastructure/terminal_window.py:163-182` | `copy_to_system_clipboard()` exits early unless `sys.platform == "darwin"`. Many Linux terminals (GNOME Terminal, Konsole, older xterm, tmux without `set-clipboard on`) ignore OSC 52. | On `sys.platform.startswith("linux")`, try Wayland (`wl-copy` when `WAYLAND_DISPLAY` is set) then X11 (`xclip -selection clipboard` or `xsel --clipboard --input` when `DISPLAY` is set). **Crucial:** do not capture `stdout`/`stderr` pipes on `xclip` (use `DEVNULL`), because `xclip` forks a background clipboard owner inheriting open pipe FDs and causes `subprocess.run(capture_output=True)` to hang until timeout. |
| **L-04** | `company_tui/capabilities/builder.py:166` | Calls `webbrowser.open(url)` unconditionally. On headless Linux servers or SSH sessions without `DISPLAY`/`WAYLAND_DISPLAY`, Python's `webbrowser` module can spawn a text-mode browser (`lynx`, `w3m`, `links`) inside the active terminal, corrupting Textual's screen. | On Linux, only invoke `webbrowser.open(url)` when `DISPLAY` or `WAYLAND_DISPLAY` is set in `os.environ` (or `BROWSER` is explicitly set). Headless runs already print `If it did not open, go to: {url}` for SSH port-forwarding. |
| **L-05** | `script.sh:10,46` | Hardcodes `SCRIPTS_DIR="${ROOT_DIR}/scripts/mac"` and prints `Developer Toolbox Inventory (macOS)`. Running `./script.sh` on Linux invokes macOS-only tools (`brew`, `codesign`, `pkgbuild`). | Dispatch by `uname -s`: `Darwin` -> `scripts/mac/`, `Linux` -> `scripts/linux/`. Display the detected OS in the header and refuse unsupported OS names cleanly. |
| **L-06** | `company_tui/application/updates.py` | `SWEEPABLE = frozenset({".exe", ".pkg", ".dmg", ".tgz", ".gz", ".part"})` already covers `.tar.gz` and `.tgz`. | Keep aligned; add `".deb"` or `".sh"` only if those formats are ever downloaded into `~/.dti/updates/`. |
| **L-07** | `.github/workflows/{check,release}.yml` | Only `windows-latest` and `macos-latest` jobs exist. | Add `check-linux` and `release-linux` jobs running on `ubuntu-22.04` (and optional `arm64` runner). |

### 2.2 Linux-Specific Packaging & Runtime Constraints

1. **`glibc` forward-incompatibility (highest-impact PyInstaller hazard on Linux):**
   - PyInstaller does **not** bundle `libc.so.6` (`glibc`). A binary frozen on a newer distro (e.g. `ubuntu-24.04` with `glibc 2.39`) fails on older distros (`ubuntu-22.04` `glibc 2.35`, Debian 12 `glibc 2.36`, RHEL/Rocky 9 `glibc 2.34`) with `version 'GLIBC_2.38' not found`.
   - **Mitigation:** Build official Linux releases on **`ubuntu-22.04`** (`glibc 2.35`) — or inside a `manylinux_2_28` (`glibc 2.28`) container if RHEL 8 / older LTS compatibility is needed.
2. **PyInstaller Linux build prerequisites:**
   - PyInstaller on Linux requires `objdump` (from `binutils`) and shared `libpython` (`libpython3.x.so`).
   - System Debian/Ubuntu Python packages sometimes ship without `libpython` unless `python3-dev` is installed, whereas **`uv`-managed CPython (`python-build-standalone`) always ships a relocatable `libpython`**! Using `uv` in `scripts/linux/setup-dev-env.sh` eliminates most distro-specific Python build failures automatically.
3. **OpenSSL CA certificates in frozen Linux binaries:**
   - When freezing a `uv` (`python-build-standalone`) or distro CPython on Linux, verify that `urllib.request.urlopen("https://api.github.com")` succeeds inside the frozen binary across distros (Debian/Ubuntu store certs at `/etc/ssl/certs/ca-certificates.crt`, Fedora/RHEL at `/etc/pki/tls/certs/ca-bundle.crt`, Alpine/openSUSE at `/etc/ssl/ca-bundle.pem`). Smoke-test `dti --version`, `list`, `doctor`, and TLS context loading (`ssl.create_default_context()`) in `check-all.sh --build`.
4. **No universal native signing/Gatekeeper equivalent:**
   - Unlike Windows Authenticode or Apple Developer ID/notarization, Linux binaries do not require code signing to execute. Release integrity is established via **`SHA256SUMS`** (generated unconditionally) plus optional **GPG detached signatures (`.asc`)** when `GPG_SIGNING_KEY` is configured.
5. **Cross-platform `.venv` collisions (shared checkouts / WSL2):**
   - A repo shared between Windows and WSL2 Linux (or synced from macOS) may contain a `.venv/Scripts/python.exe` (Windows) or Mach-O `.venv/bin/python` (macOS). `scripts/linux/setup-dev-env.sh` must detect non-ELF / Windows `.venv` directories (using `file -b` or `uname` check) and replace them cleanly.
6. **File permissions & executable bit inside `.tar.gz`:**
   - Tarballs created on Linux must preserve `0755` on `dti` / `dti-debug`, `install.sh`, and `uninstall.sh`, and avoid macOS extended attributes (`COPYFILE_DISABLE=1` / GNU `tar` clean archives).

### 2.3 Existing POSIX Infrastructure We Already Have

Because the macOS implementation was built cleanly behind POSIX abstractions, a large share of Linux runtime support **already works today**:

- **Pure-Python runtime deps:** `textual` + its transitive dependencies (`rich`, `markdown-it-py`, `mdit-py-plugins`, `linkify-it-py`, `mdurl`, `platformdirs`, `pygments`, `typing-extensions`) are 100% pure Python (`py3-none-any`) — zero native wheel issues.
- **POSIX terminal restore (`infrastructure/terminal_window.py`):** `console_modes()` and `release_terminal()` already save and restore `termios.tcgetattr`/`tcsetattr` whenever `os.name != "nt"`.
- **Window shape (`infrastructure/window_shape.py`):** Already returns `None`/`False` gracefully when `os.name != "nt"`.
- **Command preview (`domain/script_config.py`):** Already selects `./script.sh` vs `.\script.ps1` based on the action command.
- **Cross-platform `build_kind()` (`domain/updates.py`):** Already normalizes POSIX and Windows paths via `PurePosixPath(command.replace("\\", "/")).stem.lower()`.
- **Settings fixes & default-on Advanced flags:** Already cross-platform across all OSes.
- **LF line endings (`.gitattributes`):** Already enforces LF on `.sh`, `.py`, `.yml`, `.toml`, `.md`.

---

## 3. Implementation

### 3.1 Phase 1 — Linux Runtime Parity (Updates, Handover, Clipboard, Headless Safety)

1. **`company_tui/domain/updates.py`**
   - Add Linux constants:
     - `LINUX_X86_64_ASSET_PATTERN = "*-linux-x86_64*.tar.gz"`
     - `LINUX_ARM64_ASSET_PATTERN = "*-linux-arm64*.tar.gz"`
     - `LINUX_ASSET_PATTERN = "*-linux*.tar.gz"`
     - `LINUX_INSTALLER_SUFFIXES: tuple[str, ...] = (".tar.gz", ".tgz")`
   - Include all three Linux patterns in `KNOWN_DEFAULT_ASSET_PATTERNS`.
   - Extend `default_asset_pattern(platform_name, machine)`:
     - `target.startswith("linux")` -> `x86_64`/`amd64` -> `LINUX_X86_64_ASSET_PATTERN`; `arm64`/`aarch64` -> `LINUX_ARM64_ASSET_PATTERN`; else `LINUX_ASSET_PATTERN`.
   - Extend `installer_suffixes(platform_name)` and `default_installer_filename(tag, platform_name)` for `target.startswith("linux")`.

2. **`company_tui/infrastructure/handover.py`**
   - Add `NOT_LINUX = "installing Linux updates only runs on Linux"`, `LINUX_SCRIPT_NAME = "{slug}-update-{pid}.sh"`, and `LINUX_SCRIPT`:
     - POSIX `/bin/sh` script receiving positional arguments (`$1` PID, `$2` timeout, `$3` archive path, `$4` relaunch path, `$5` optional log path).
     - Waits via `kill -0 "$WAIT_PID"` up to `$TIMEOUT`.
     - Determines `slug` (`dti` vs `dti-debug` from `*-released*` / `$RELAUNCH`).
     - Extracts `.tar.gz`/`.tgz` into a `mktemp -d` staging folder, atomically swaps `${XDG_DATA_HOME:-$HOME/.local/share}/${slug}` (keeping `.old` for rollback until `mv` succeeds), renames `dti` -> `dti-debug` when needed, updates `~/.local/bin/${slug}` symlink, removes `.old`, and deletes log on success (keeps log on failure) + deletes itself via `trap cleanup EXIT`.
   - Add `LinuxHandover(HandoverPort)` mirroring `MacOSHandover` (`start_new_session=True`, `close_fds=True`, `stdin/stdout/stderr=DEVNULL`, cleans up script if `Popen` raises `OSError`).
   - Update `default_handover()`:
     - `sys.platform == "darwin"` -> `MacOSHandover()`
     - `sys.platform.startswith("linux")` -> `LinuxHandover()`
     - else -> `WindowsHandover()`.

3. **`company_tui/infrastructure/terminal_window.py`**
   - Extend `copy_to_system_clipboard(text: str) -> bool`:
     - Keep `pbcopy` on `darwin`.
     - On `sys.platform.startswith("linux")`:
       - Build candidate command list based on environment:
         - If `os.environ.get("WAYLAND_DISPLAY")` and `shutil.which("wl-copy")`: `("wl-copy",)`
         - If `os.environ.get("DISPLAY")`: `("xclip", "-selection", "clipboard")` if found, else `("xsel", "--clipboard", "--input")` if found.
       - Run with `input=text, text=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, shell=False, timeout=2` (explicit `DEVNULL`, **never** `capture_output=True`, to avoid `xclip` background-owner pipe hangs).

4. **`company_tui/capabilities/builder.py`**
   - Add small helper `_can_open_browser() -> bool`:
     - Returns `True` on Windows and macOS; on `sys.platform.startswith("linux")`, returns `bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY") or os.environ.get("BROWSER"))`.
   - Skip `webbrowser.open(url)` when `_can_open_browser()` is `False` (the URL is already printed to the panel terminal via `BY_HAND`).

### 3.2 Phase 2 — Unified `./script.sh` Dispatcher & `scripts/linux/` Pipeline

1. **Update `script.sh`:**
   - Detect `OS_NAME="$(uname -s)"`:
     - `Darwin` -> `SCRIPTS_DIR="${ROOT_DIR}/scripts/mac"`, `OS_LABEL="macOS"`
     - `Linux` -> `SCRIPTS_DIR="${ROOT_DIR}/scripts/linux"`, `OS_LABEL="Linux"`
     - Anything else -> exit 1 with a clear message naming supported OSes (`macOS`, `Linux`) and `.\script.ps1` for Windows.

2. **Create `scripts/linux/` mirroring `scripts/mac/`:**
   - `scripts/linux/lib/app-version.sh`: `repo_root`, `read_version`, `deb_version` (`0.4.1+34` -> `0.4.1-34` or `0.4.1+34` Debian-valid), `host_arch` (`x86_64` / `arm64`), `python_is_supported`, `resolve_python`, `pyproject_version`, `lock_version`.
   - `scripts/linux/lib/signing.sh`: `write_sha256` (using `sha256sum`), optional `gpg_sign` (`gpg --armor --detach-sign` when `--sign` and `GPG_SIGNING_KEY` are configured).
   - `scripts/linux/setup-dev-env.sh`: one-shot Linux dev setup (see Section 4.1).
   - `scripts/linux/check-all.sh`: Linux gate (`python`, `textual`, `tests` failing on 0 discovered, `version`, `secrets`, `workflow calls`, `ruff`, `shell syntax` over `script.sh` + `scripts/linux/`, optional `--build` freeze + `--version` + TLS check, `--install-hook`).
   - `scripts/linux/build-app.sh`: PyInstaller `--onedir --console --add-data "${ROOT}/VERSION:." --collect-all textual`, asserts `VERSION` landed in bundle, outputs `dist/dti-<ver>-linux-<arch>/`.
   - `scripts/linux/build-installer.sh`: packages `dist/dti-<ver>-linux-<arch>[-released].tar.gz` (with bundled `install.sh` + `uninstall.sh`), optional `.deb` (`--deb` when `dpkg-deb` is available), and `SHA256SUMS` / `.sha256` (plus optional `.asc` with `--sign`).
   - `scripts/linux/benchmark.sh`: interleaved startup benchmark across `-O0`, `-O1`, `-O2` (same contract as `scripts/mac/benchmark.sh`).
   - `scripts/linux/pkg/install.sh`: per-user installer bundled inside the `.tar.gz` (installs to `${XDG_DATA_HOME:-$HOME/.local/share}/{dti,dti-debug}`, symlinks `~/.local/bin/{dti,dti-debug}`, idempotently adds fenced PATH block to `~/.profile` and `~/.bashrc`/`~/.zshrc` if present).
   - `scripts/linux/pkg/uninstall.sh`: removes only its own install slug + symlink, strips the fenced PATH block only when neither `dti` nor `dti-debug` remains, and leaves `~/.dti` untouched.
   - `scripts/linux/pkg/control.tmpl`: Debian `DEBIAN/control` template for optional `.deb` generation (`--deb`).

### 3.3 Phase 3 — GitHub Actions CI & Release Pipeline (`ubuntu-22.04`)

1. **`.github/workflows/check.yml`**
   - Add `check-linux` job (`runs-on: ubuntu-22.04`, `timeout-minutes: 30`) alongside `check` (`windows-latest`) and `check-macos` (`macos-latest`):
     - Locate pip/uv cache, restore `actions/cache@v6`.
     - `./script.sh setup-dev-env --lint`
     - `./script.sh check-all`

2. **`.github/workflows/release.yml`**
   - Add `release-linux` job (`needs: [release]`, `runs-on: ubuntu-22.04`, `timeout-minutes: 60`) alongside `release-macos`:
     - Check out `ref: ${{ inputs.tag && needs.release.outputs.tag || '' }}`.
     - Ensure `binutils` (`objdump`) is present (already on `ubuntu-22.04`).
     - `./script.sh setup-dev-env --build --lint`
     - `./script.sh check-all`
     - `./script.sh build-app ...`
     - `./script.sh benchmark --no-build --levels ${{ inputs.optimize }} --runs 9`
     - `./script.sh build-installer ...` (produces `.tar.gz`, `.sha256`, and optionally `.deb`)
     - If `inputs.tag && inputs.installer`: `gh release upload "${{ needs.release.outputs.tag }}" dist/*-linux-*.tar.gz dist/*-linux-*.sha256 --clobber` (and `.deb` if built).
     - If `!inputs.tag && inputs.installer`: `actions/upload-artifact@v7` (`rehearsal-linux-${{ needs.release.outputs.version }}`).
   - Preserve the `workflow calls` literal-token rule (`docs/pitfalls.md 7.1`) for all `script.ps1` calls.

### 3.4 Phase 4 — Tests, Decisions & Documentation Sync

1. **New test suite `tests/test_linux_handover.py`:**
   - `LINUX_SCRIPT` passes `/bin/sh -n`.
   - `LinuxHandover`: refuses non-Linux host, refuses missing archive, launches `/bin/sh` with `start_new_session=True` and positional arguments (awkward paths with spaces/quotes/`$HOME` never interpolated into script text), cleans up script on `Popen` `OSError`.
   - `default_handover()` selects `LinuxHandover` on `linux`, `MacOSHandover` on `darwin`, `WindowsHandover` on `win32`.
   - `domain/updates.py`: `default_asset_pattern("linux", "x86_64")` / `("linux", "aarch64")`, `is_installer_file()` on `linux`, `default_installer_filename("", "linux")`, cross-OS normalization in `settings_document.py`.
   - `terminal_window.copy_to_system_clipboard()` on `linux`: selects `wl-copy` when `WAYLAND_DISPLAY` is set, falls back to `xclip -selection clipboard` / `xsel --clipboard --input` when `DISPLAY` is set, passes `stdout=DEVNULL, stderr=DEVNULL` (never `capture_output=True`), returns `False` when headless.
   - `BuilderCapability`: skips `webbrowser.open` on headless Linux (`DISPLAY` and `WAYLAND_DISPLAY` unset).
2. **Update `tests/test_settings_document.py`:** test Linux default `asset_pattern` normalization across OSes.
3. **Decisions & docs:**
   - Add `docs/decisions/0009-linux-build-and-packaging.md` and register in `docs/decisions/README.md`.
   - Amend `docs/decisions/0004-the-toolbox-can-install-its-own-update.md` for `LinuxHandover` and Linux asset patterns.
   - Add Linux pitfalls section to `docs/pitfalls.md` (`glibc` baseline, `xclip` FD hang, headless `webbrowser` text-mode hijacking, `binutils`/`objdump`).
   - Update `CLAUDE.md` and `README.md` (`./script.sh` now covers both macOS and Linux).

---

## 4. Build Processes (Linux Local & CI)

### 4.1 One-Shot Local Dev Setup (`./script.sh setup-dev-env`)

A single command gets any Linux machine (Ubuntu, Debian, Fedora, Arch, WSL2) ready to develop, test, lint, and freeze DTI:

```sh
./script.sh setup-dev-env
```

What it does by default (zero flags):

1. Detects and removes any foreign `.venv` (Windows `.venv/Scripts` or macOS Mach-O `.venv/bin/python`) or recreates on `--clean`.
2. Ensures `uv` is available: checks `PATH` and `~/.local/bin/uv`; if missing (and not in CI / not `--no-brew`/`--no-install-uv`), installs `uv` via the official distro-agnostic installer (`curl -LsSf https://astral.sh/uv/install.sh | sh`) or falls back to Python 3.11+ `venv` + `pip`.
3. Creates `.venv` and runs `uv sync --frozen --inexact` (installing editable `company_tui`, `textual`, and locked `ruff`), then installs `PyInstaller` (`--no-build` / `--no-lint` to opt out).
4. Wires `.git/hooks/pre-push` -> `./script.sh check-all` (`--no-hook` to skip; skipped in CI).
5. Checks Linux tooling (`objdump`/`binutils`, `tar`, `sha256sum`, `dpkg-deb`, `wl-copy`/`xclip`/`xsel`, `git`, `node`, `npm`) and verifies `.venv/bin/dti --version`.

Selective flags `--lint` and `--build` remain supported for fast GitHub Actions CI jobs.

### 4.2 Local Build Pipeline (`./script.sh`)

```sh
./script.sh                                 # list Linux commands from scripts/linux/
./script.sh setup-dev-env                   # one-shot dev setup (uv, .venv, ruff, PyInstaller, hook)
./script.sh check-all                       # unit tests, ruff, version, secrets, shell syntax
./script.sh check-all --build               # gate + freeze + startup smoke test
./script.sh build-app                       # freeze debug build -> dist/dti-<ver>-linux-<arch>/
./script.sh build-app --released            # freeze official build
./script.sh build-app --optimize 1          # test bytecode optimization level
./script.sh build-app --python 3.13         # freeze against a specific uv-managed CPython
./script.sh benchmark --levels 0,1,2        # interleaved startup benchmark
./script.sh build-installer                 # package debug .tar.gz + .sha256
./script.sh build-installer --released      # package official .tar.gz + .sha256
./script.sh build-installer --released --deb # also emit a .deb package (when dpkg-deb is present)
```

### 4.3 Install Layout & Release/Debug Isolation (XDG Compliant)

Mirrors Windows (`%LOCALAPPDATA%\Programs`) and macOS (`~/Library/Application Support`) with strict release/debug isolation and no root prompt:

| | Official Release (`--released`) | Debug Build (default) |
|---|---|---|
| Install directory | `${XDG_DATA_HOME:-~/.local/share}/dti` | `${XDG_DATA_HOME:-~/.local/share}/dti-debug` |
| Command symlink | `~/.local/bin/dti` | `~/.local/bin/dti-debug` |
| Archive filename | `dti-<ver>-linux-<arch>-released.tar.gz` | `dti-<ver>-linux-<arch>.tar.gz` |
| Optional `.deb` package | `dti` (`dti_<ver>_<deb_arch>.deb`) | `dti-debug` (`dti-debug_<ver>_<deb_arch>.deb`) |
| Shared user store | `~/.dti` (untouched by uninstall) | `~/.dti` (untouched by uninstall) |

Installing from a downloaded `.tar.gz`:

```sh
tar -xzf dti-<ver>-linux-x86_64-released.tar.gz
./dti-<ver>-linux-x86_64-released/install.sh
```

Uninstalling later:

```sh
~/.local/share/dti/uninstall.sh         # or ~/.local/share/dti-debug/uninstall.sh
```

### 4.4 Packaging Formats (`.tar.gz` Primary + Optional `.deb` & Checksums)

| Format | Scope | Root Needed? | Self-Update Target? | Notes |
|---|---|---|---|---|
| **`.tar.gz`** (Primary) | Universal Linux (Ubuntu, Debian, Fedora, Arch, WSL2) | **No** | **Yes** | Contains PyInstaller onedir bundle + `install.sh` + `uninstall.sh`; extracted atomically by `LinuxHandover`. |
| **`.sha256`** | Checksum companion | No | — | Generated automatically for every artifact (`sha256sum`). |
| **`.deb`** (Optional, `--deb`) | Debian / Ubuntu | Yes (`dpkg -i` / `apt`) | No (managed by `apt`/`dpkg`) | Built with stock `dpkg-deb --build` (no extra tools on Ubuntu runners). Installs under `/opt/dti` (or `/opt/dti-debug`) with `/usr/local/bin/dti` symlink. |

### 4.5 `glibc` Portability, OpenSSL Certs & Integrity Verification

- **Build baseline:** Official CI releases freeze on **`ubuntu-22.04`** (`glibc 2.35`), compatible with Ubuntu 22.04+, Ubuntu 24.04+, Debian 12+, Fedora 38+, openSUSE Leap 15.6+, Arch, and WSL2.
- **Check `glibc` ceiling after build:** `build-app.sh` can optionally inspect `objdump -T` / `readelf` on `dist/.../dti` and print the maximum required `GLIBC_2.x` symbol version so accidental regressions (e.g. runner upgrade to `ubuntu-26.04`) are visible in build logs.
- **Optional GPG signing:** When `--sign` is passed and `GPG_SIGNING_KEY` is configured, `signing.sh` writes detached armored `.asc` signatures alongside `.sha256`. Missing GPG credentials warn and continue unsigned (matching macOS and Windows behavior).

### 4.6 In-App Self-Update Handover on Linux

1. `UpdateWatch` matches `*-linux-x86_64*.tar.gz` (or `*-linux-arm64*.tar.gz`) on GitHub Releases and downloads it into `~/.dti/updates/`.
2. User presses `Ctrl+U` -> `InstallingScreen` opens -> `LinuxHandover.hand_over(archive)` writes `${TMPDIR:-/tmp}/dti-update-<pid>.sh` and spawns `/bin/sh <script> <pid> <timeout> <archive> <relaunch>` with `start_new_session=True`.
3. DTI exits immediately.
4. Waiter polls `kill -0 "$WAIT_PID"` until DTI exits, extracts the `.tar.gz` into a temp directory, swaps `${XDG_DATA_HOME:-$HOME/.local/share}/{dti,dti-debug}` atomically (with `.old` rollback on error), refreshes `~/.local/bin/{dti,dti-debug}`, deletes `.old`, deletes its log on success (keeps it on failure), and removes itself.
5. Note on system-installed `.deb`: if `sys.executable` resides in a non-writable system path (e.g. `/opt/dti` owned by `root`), `LinuxHandover` should either refuse cleanly with an actionable message (`Re-install using dpkg/apt`) or install per-user only when `XDG_DATA_HOME` is active — avoid shadowing a root `/usr/local/bin/dti` silently!

### 4.7 Benchmarking & Release Workflow (GitHub Actions)

- `check.yml`: runs `check` (`windows-latest`), `check-macos` (`macos-latest`), and `check-linux` (`ubuntu-22.04`) in parallel on every PR and push to `main`.
- `release.yml`:
  1. `release` (`windows-latest`): bumps version, runs Windows gate, freezes, updates README benchmark table, builds NSIS `.exe`, pushes tag (if `tag = true`), and creates the GitHub Release (or uploads rehearsal artifact).
  2. `release-macos` (`macos-latest`, `needs: [release]`): checks out tag (or branch on rehearsal), runs macOS gate, freezes, benchmarks, builds `.pkg` + `.tar.gz`, uploads to release / rehearsal artifacts.
  3. `release-linux` (`ubuntu-22.04`, `needs: [release]`): checks out tag (or branch on rehearsal), runs Linux gate, freezes, benchmarks, builds `.tar.gz` + `.sha256` (and optional `.deb`), uploads to release / rehearsal artifacts.

### 4.8 Pre-Release Verification Checklist

- [ ] `./script.sh setup-dev-env` succeeds from a clean Linux checkout (including replacing a Windows `.venv`).
- [ ] `./script.sh check-all --build` passes all checks (unit tests, ruff, version, secrets, workflow calls, shell syntax, frozen binary `--version`).
- [ ] Frozen binary runs `--version`, `list`, `doctor`, and interactive TUI on Linux with zero system Python on PATH.
- [ ] `tar -xzf ... && ./.../install.sh` installs `dti` and `dti-debug` side by side without `sudo`; `uninstall.sh` removes only its own slug and preserves `~/.dti`.
- [ ] `COPY` works under Wayland (`wl-copy`) and X11 (`xclip`/`xsel`) without hanging, and `Builder` does not launch a text browser in headless SSH sessions.
- [ ] In-app `Ctrl+U` update handover cleanly replaces a running frozen `dti-debug` via `.tar.gz` and cleans up its waiter script/log.
- [ ] `release.yml` rehearsal (`tag = false`) uploads Windows `.exe`, macOS `.pkg`/`.tar.gz`, and Linux `.tar.gz`/`.sha256` artifacts cleanly.

---

## 5. Open Decisions

Before starting implementation, confirm your preference on two small choices:

1. **Linux architectures in CI (`release.yml`):**
   - Start with **`x86_64` (`ubuntu-22.04`) only**, or add a **`linux/arm64` (`ubuntu-22.04-arm`)** matrix leg at the same time?
2. **Linux package formats in releases:**
   - **`.tar.gz` + `.sha256` only** (universal, zero-sudo, self-updating), or **also attach `.deb`** (for Ubuntu/Debian `apt`/`dpkg` users)?

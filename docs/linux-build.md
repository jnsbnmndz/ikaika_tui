# Linux Build, Runtime Parity & Packaging

> **Scope:** Planning and engineering specification for running, freezing, packaging, self-updating, and releasing DTI natively on Linux (`x86_64` and `arm64`/`aarch64`).
>
> **Status:** Implemented and verified inside `ubuntu:22.04` (`linux/amd64`) Docker via `./script.sh verify-linux` (recorded in `docs/decisions/0009-linux-build-and-packaging.md` and `docs/pitfalls.md` 13.5). Only interactive desktop/TUI smoke tests and a GitHub `release.yml` rehearsal remain in Section 4.8.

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
| ~~**Phase 1**~~ | ~~Linux runtime parity: `domain/updates.py` Linux patterns/suffixes, `LinuxHandover` + `default_handover()`, Wayland/X11 clipboard helper, headless Builder guard, `SWEEPABLE` update~~ | ~~Done~~ |
| ~~**Phase 2**~~ | ~~OS-dispatching `./script.sh` (`Darwin` -> `scripts/mac/`, `Linux` -> `scripts/linux/`) and full `scripts/linux/` toolchain (`setup-dev-env`, `check-all`, `build-app`, `build-installer`, `benchmark`, `pkg/` templates)~~ | ~~Done~~ |
| ~~**Phase 3**~~ | ~~GitHub Actions: add `check-linux` to `.github/workflows/check.yml` and `release-linux` to `.github/workflows/release.yml` (targeting `ubuntu-22.04`, building `.tar.gz` + `.sha256` + `.deb`)~~ | ~~Done~~ |
| ~~**Phase 4**~~ | ~~Tests (`test_linux_handover.py` + `test_settings_document.py` cross-OS pattern normalization), ADR `0009-linux-build-and-packaging.md`, amend ADR `0004`, update `docs/pitfalls.md`, `CLAUDE.md`, `README.md`~~ | ~~Done~~ |

---

## 2. Findings

### 2.1 Linux Gaps in the Current Codebase

Every gap below was verified directly against the current repository state on `feat/mac-build`:

| ID | File & Location | Current Behavior on Linux | Required Fix |
|---|---|---|---|
| ~~**L-01**~~ | ~~`company_tui/domain/updates.py:38-78`~~ | ~~Linux fell through to Windows defaults.~~ | ~~Added Linux asset globs, `.tar.gz`/`.tgz` suffixes, fallback filename, and `KNOWN_DEFAULT_ASSET_PATTERNS`.~~ |
| ~~**L-02**~~ | ~~`company_tui/infrastructure/handover.py:293-346`~~ | ~~Linux fell through to `WindowsHandover`.~~ | ~~Added `LinuxHandover` + `LINUX_SCRIPT` + unwritable system-dir guard; wired in `default_handover()`.~~ |
| ~~**L-03**~~ | ~~`company_tui/infrastructure/terminal_window.py:163-182`~~ | ~~`copy_to_system_clipboard()` skipped Linux.~~ | ~~Added Wayland (`wl-copy`) & X11 (`xclip`/`xsel`) support using `DEVNULL` streams.~~ |
| ~~**L-04**~~ | ~~`company_tui/capabilities/builder.py:166`~~ | ~~Unconditional `webbrowser.open(url)` on headless Linux.~~ | ~~Added `_can_open_browser()` checking `DISPLAY`/`WAYLAND_DISPLAY`/`BROWSER`.~~ |
| ~~**L-05**~~ | ~~`script.sh:10,46`~~ | ~~Hardcoded `scripts/mac`.~~ | ~~Dispatches via `uname -s` (`Darwin` -> `scripts/mac/`, `Linux` -> `scripts/linux/`).~~ |
| ~~**L-06**~~ | ~~`company_tui/application/updates.py`~~ | ~~`SWEEPABLE` already covers `.tar.gz`/`.tgz`.~~ | ~~Verified aligned.~~ |
| ~~**L-07**~~ | ~~`.github/workflows/{check,release}.yml`~~ | ~~Only Windows and macOS jobs existed.~~ | ~~Added `check-linux` and `release-linux` on `ubuntu-22.04`.~~ |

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

### ~~3.1 Phase 1 — Linux Runtime Parity (Updates, Handover, Clipboard, Headless Safety)~~ *(Done)*

1. ~~**`company_tui/domain/updates.py`**~~
   - ~~Add Linux constants (`LINUX_X86_64_ASSET_PATTERN`, `LINUX_ARM64_ASSET_PATTERN`, `LINUX_ASSET_PATTERN`, `LINUX_INSTALLER_SUFFIXES`, `KNOWN_DEFAULT_ASSET_PATTERNS`) and extend `default_asset_pattern()`, `installer_suffixes()`, and `default_installer_filename()` for `linux`.~~
2. ~~**`company_tui/infrastructure/handover.py`**~~
   - ~~Add `NOT_LINUX`, `SYSTEM_INSTALL`, `LINUX_SCRIPT_NAME`, `LINUX_SCRIPT`, and `LinuxHandover(HandoverPort)`; update `default_handover()` to select `LinuxHandover` on Linux.~~
3. ~~**`company_tui/infrastructure/terminal_window.py`**~~
   - ~~Extend `copy_to_system_clipboard()` with Wayland (`wl-copy`) and X11 (`xclip`/`xsel`) support using `stdout=DEVNULL, stderr=DEVNULL`.~~
4. ~~**`company_tui/capabilities/builder.py`**~~
   - ~~Add `_can_open_browser()` so headless Linux/SSH sessions skip `webbrowser.open(url)` and do not hijack Textual with a text-mode browser.~~

### ~~3.2 Phase 2 — Unified `./script.sh` Dispatcher & `scripts/linux/` Pipeline~~ *(Done)*

1. ~~**Update `script.sh`:** auto-dispatches via `uname -s` (`Darwin` -> `scripts/mac/`, `Linux` -> `scripts/linux/`).~~
2. ~~**Create `scripts/linux/` mirroring `scripts/mac/`:** `lib/{app-version,signing}.sh`, `setup-dev-env.sh`, `check-all.sh`, `build-app.sh`, `build-installer.sh`, `benchmark.sh`, and `pkg/{install.sh,uninstall.sh,control.tmpl}`; `scripts/mac/check-all.sh` also syntax-checks `scripts/linux/`.~~

### ~~3.3 Phase 3 — GitHub Actions CI & Release Pipeline (`ubuntu-22.04`)~~ *(Done)*

1. ~~**`.github/workflows/check.yml`:** added `check-linux` on `ubuntu-22.04`.~~
2. ~~**`.github/workflows/release.yml`:** added `release-linux` on `ubuntu-22.04` (`--deb`, uploading `.tar.gz`, `.deb`, and `.sha256` to releases and rehearsal artifacts).~~

### ~~3.4 Phase 4 — Tests, Decisions & Documentation Sync~~ *(Done)*

1. ~~**`tests/test_linux_handover.py`:** tests `LINUX_SCRIPT` `/bin/sh -n`, `LinuxHandover`, `default_handover()`, Linux update rules, Wayland/X11 clipboard (`DEVNULL` streams), headless Builder guard, and temp-`HOME` `install.sh`/`uninstall.sh` round-trip.~~
2. ~~**`tests/test_settings_document.py`:** tests cross-OS `asset_pattern` normalization including Linux patterns.~~
3. ~~**Decisions & docs:** added `docs/decisions/0009-linux-build-and-packaging.md`, registered in `docs/decisions/README.md`, amended `docs/decisions/0004`, updated `docs/pitfalls.md` (13.5), `CLAUDE.md`, and `README.md`.~~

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

- [x] ~~`./script.sh setup-dev-env` succeeds from a clean Linux checkout (verified in `ubuntu:22.04` `linux/amd64` Docker: installed `uv 0.13.13`, Python `3.15.2`, `textual 8.2.8`, locked `ruff 0.16.6`, `pyinstaller 6.22.3`).~~
- [x] ~~`./script.sh check-all --build` passes all checks (verified in `ubuntu:22.04` `linux/amd64` Docker: 693 unit tests, `ruff`, `version`, `secrets`, `workflow calls`, `bash -n`, frozen ELF `--version`).~~
- [x] ~~Frozen binary runs `--version` on Linux with zero system Python on PATH (verified in `ubuntu:22.04` Docker via both `.tar.gz` and `.deb` installs);~~ interactive TUI manual walkthrough still pending on a desktop Linux/WSL terminal.
- [x] ~~`tar -xzf ... && ./.../install.sh` installs `dti` and `dti-debug` side by side without `sudo`; `uninstall.sh` removes only its own slug and preserves `~/.dti` (verified in `ubuntu:22.04` Docker + `dpkg -i` / `dpkg -r` `.deb` round-trip).~~
- [ ] `COPY` works live under desktop Wayland (`wl-copy`) and X11 (`xclip`/`xsel`) without hanging, and `Builder` does not launch a text browser in headless SSH sessions *(unit-tested in `tests/test_linux_handover.py`; manual desktop check optional)*.
- [ ] In-app `Ctrl+U` update handover cleanly replaces a running frozen `dti-debug` via `.tar.gz` and cleans up its waiter script/log *(unit-tested in `tests/test_linux_handover.py`; live end-to-end check on Linux/WSL optional)*.
- [ ] `release.yml` rehearsal (`tag = false`) uploads Windows `.exe`, macOS `.pkg`/`.tar.gz`, and Linux `.tar.gz`/`.deb`/`.sha256` artifacts cleanly on GitHub Actions.

---

## 5. ~~Open Decisions~~ *(Settled)*

1. ~~**Linux architectures in CI (`release.yml`):**~~ Settled on **`ubuntu-22.04` (`x86_64`)** in CI (works on both public and private GitHub repos); `scripts/linux/` and `domain/updates.py` support `arm64`/`aarch64` natively when built on Linux ARM hardware or runners.
2. ~~**Linux package formats in releases:**~~ Settled on **`.tar.gz` + `.sha256` AND `.deb`** (`--deb` enabled in `release-linux`).

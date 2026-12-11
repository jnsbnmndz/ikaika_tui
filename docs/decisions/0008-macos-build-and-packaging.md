# 8. macOS builds use one POSIX entry point and per-user `.pkg` + `.tar.gz` packaging

> **Status: ACCEPTED (2026-12-05).** Entry point `script.sh`, scripts under `scripts/mac/`,
> packaging templates `scripts/mac/pkg/`, CI jobs in `.github/workflows/{check,release}.yml`.

## Context

DTI's runtime Python code is pure Python plus Textual, while its build, installer, and
self-update handover were Windows-only (`script.ps1`, NSIS, `WindowsHandover`). Developers
on Apple Silicon and Intel Macs need the same one-command gate, standalone frozen build,
and no-sudo installation contract that Windows already has.

## Decision

### One bash entry point (`./script.sh`) beside `.\script.ps1`

`./script.sh` discovers subcommands under `scripts/mac/` the same way `.\script.ps1`
discovers subcommands under `scripts/`, and GitHub Actions' `check-macos` and
`release-macos` jobs call `./script.sh` rather than restating build logic in YAML.
PowerShell scripts on Windows stay untouched.

### Per-user `.pkg` (`enable_currentUserHome="true"`) plus portable `.tar.gz`

Every macOS build produces two artifacts per architecture (`arm64` or `x86_64`):

- **`.pkg`** built with `pkgbuild` + `productbuild` using `distribution.xml.tmpl` with
  `enable_currentUserHome="true"` exclusively. Installs without administrator privileges
  into `~/Library/Application Support/dti` (or `dti-debug`), removes any prior install in
  `preinstall` so obsolete `_internal/` files never linger, symlinks `~/.local/bin/dti`
  (or `dti-debug`) in `postinstall`, and idempotently adds a fenced PATH block to
  `~/.zprofile` (and `~/.bash_profile` if present).
- **`.tar.gz`** portable archive of the same onedir tree for air-gapped or manual installs.

### Release and debug isolation mirrors Windows

| | release (`--released`) | debug (default) |
|---|---|---|
| Directory | `~/Library/Application Support/dti` | `~/Library/Application Support/dti-debug` |
| Command | `~/.local/bin/dti` | `~/.local/bin/dti-debug` |
| Package ID | `com.dti.toolbox` | `com.dti.toolbox.debug` |
| Artifact suffix | `-released` | *(none)* |

Both share `~/.dti`, and `uninstall.sh` removes only its own install slug and symlink,
stripping the PATH block only when neither `dti` nor `dti-debug` remains.

### Ad-hoc signing by default; Developer ID + notarization opt-in

Apple Silicon terminates unsigned `arm64` Mach-O binaries with `SIGKILL`. `build-app.sh`
always signs every Mach-O file inside the frozen directory (inside-out, then the main
executable, verified with `codesign --verify --strict`) — ad-hoc (`codesign -s -`) by
default, or hardened Developer ID (`--options runtime --timestamp`) when `--sign` and
`APPLE_SIGN_IDENTITY` are provided. `build-installer.sh` supports `productsign` (`--sign`)
and `xcrun notarytool` + `stapler` (`--notarize`) when Apple credentials are present.

## Alternatives rejected

- **Requiring `pwsh` on macOS for builds.** Adds an unnecessary runtime prerequisite on
  every Mac developer machine and runner when macOS ships `bash`, `pkgbuild`,
  `productbuild`, and `codesign` out of the box.
- **System-wide `/usr/local` or `/Applications` install.** Breaks the per-user, no-sudo
  contract shared with Windows NSIS and breaks unattended self-update handover.
- **Universal2 single fat binary by default.** Requires dual-arch Python frameworks and
  doubles bundle size; native `arm64` (and `x86_64` when built on Intel) matches GitHub's
  native runners and `default_asset_pattern()` selects the matching architecture.

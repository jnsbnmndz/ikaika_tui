# 9. Linux builds share `./script.sh` and ship per-user XDG `.tar.gz` + optional `.deb`

> **Status: ACCEPTED (2026-12-06).** Dispatcher `script.sh`, scripts under `scripts/linux/`,
> templates `scripts/linux/pkg/`, handover `infrastructure/handover.py: LinuxHandover`,
> CI jobs in `.github/workflows/{check,release}.yml`.

## Context

With Windows (`script.ps1`, NSIS) and macOS (`script.sh` -> `scripts/mac/`, per-user
`.pkg` + `.tar.gz`) in place, Linux developers (native desktop, headless servers/containers,
and WSL2) need the same one-command setup, gate, standalone freeze, per-user no-root
install, and self-update contract.

## Decision

### `./script.sh` dispatches by `uname -s`

One POSIX entry point covers both macOS and Linux: `Darwin` dispatches to `scripts/mac/`
and `Linux` dispatches to `scripts/linux/`. Local workflows and GitHub Actions call the
exact same `./script.sh` commands on both operating systems.

### Freeze on `ubuntu-22.04` (`glibc 2.35` baseline)

PyInstaller does not bundle `libc.so.6`. Building Linux releases on `ubuntu-22.04` ensures
the frozen ELF binary runs across Ubuntu 22.04+, Ubuntu 24.04+, Debian 12+, Fedora 38+,
Arch, and WSL2, rather than failing on older systems with `GLIBC_2.38 not found`.
`build-app.sh` prints the maximum required `GLIBC_2.x` symbol version via `objdump -T`.

### Per-user XDG `.tar.gz` (primary, self-updating) plus optional `.deb` and `.sha256`

- **`.tar.gz` (primary):** Ships the PyInstaller onedir tree with `install.sh` and
  `uninstall.sh`. Installs with no `sudo` into `${XDG_DATA_HOME:-~/.local/share}/dti` (or
  `dti-debug`), symlinks `~/.local/bin/dti` (or `dti-debug`), adds a fenced PATH block to
  `~/.profile` (and `~/.bashrc`/`~/.zshrc` if present), and leaves `~/.dti` untouched on
  uninstall. This is the format `LinuxHandover` extracts atomically for `Ctrl+U` updates.
- **`.sha256`:** Written automatically for every release artifact (`sha256sum`); optional
  GPG detached signatures (`.asc`) when `--sign` and `GPG_SIGNING_KEY` are configured.
- **`.deb` (optional, `--deb`):** Built via `dpkg-deb` into `/opt/{dti,dti-debug}` with a
  `/usr/local/bin/{dti,dti-debug}` symlink. `LinuxHandover` checks writability of a frozen
  build's install directory so a root-owned `.deb` install refuses in-app self-update with
  an actionable message instead of shadowing `/usr/local/bin/dti`.

### Wayland/X11 clipboard and headless Builder safety

`terminal_window.copy_to_system_clipboard()` uses `wl-copy` (Wayland) or
`xclip`/`xsel` (X11) with `stdout=DEVNULL, stderr=DEVNULL` — never `capture_output=True`,
because `xclip` forks a background clipboard owner holding stdout/stderr pipes open and
hangs `subprocess.run`. `capabilities/builder.py` skips `webbrowser.open()` on headless
Linux sessions (no `DISPLAY`/`WAYLAND_DISPLAY`/`BROWSER`) so Python never spawns a
text-mode browser over Textual.

## Alternatives rejected

- **Building releases on `ubuntu-latest` (`24.04`).** Pins the binary to `glibc 2.39` and
  breaks Ubuntu 22.04 LTS, Debian 12, and RHEL 9.
- **AppImage as the sole artifact.** Requires FUSE (`libfuse2`, absent by default on Ubuntu
  22.04+ and containers) and adds build-time `appimagetool` dependency.
- **Sharing a single monolithic script directory for macOS and Linux.** Mixes Apple
  `pkgbuild`/`codesign`/`brew` logic with Linux `objdump`/`dpkg-deb`/`XDG` logic.

#!/usr/bin/env bash
# Sets up everything needed to run, test, lint, and build DTI on macOS in one command.
#
#     ./script.sh setup-dev-env [--clean] [--python 3.13] [--no-build] [--no-lint] [--no-hook] [--no-brew]
#
# With no selective flags (--build / --lint), installs uv (via Homebrew if missing) and act
# (when Docker is present), creates a macOS .venv (replacing any Windows .venv), installs
# company_tui + ruff + PyInstaller, wires the pre-push git hook, and checks macOS/Docker tools.
# Selective flags (--lint, --build) stay supported for fast CI jobs.

set -euo pipefail

# shellcheck source=scripts/mac/lib/app-version.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib/app-version.sh"

BUILD=1
LINT=1
INSTALL_HOOK=1
ENSURE_UV=1
CLEAN=0
PYTHON_SPEC=""
SELECTIVE=0
REQ_BUILD=0
REQ_LINT=0

while [ "$#" -gt 0 ]; do
    case "$1" in
        --build|-Build)
            SELECTIVE=1
            REQ_BUILD=1
            ;;
        --lint|-Lint)
            SELECTIVE=1
            REQ_LINT=1
            ;;
        --no-build) BUILD=0 ;;
        --no-lint) LINT=0 ;;
        --no-hook) INSTALL_HOOK=0 ;;
        --no-brew) ENSURE_UV=0 ;;
        --clean|-Clean) CLEAN=1 ;;
        --python|-Python)
            shift
            PYTHON_SPEC="${1:-}"
            ;;
        --help|-h|-Help)
            cat <<'EOF'

  setup-dev-env - set up everything dev-related on macOS in one run.

  Usage
    ./script.sh setup-dev-env [options]

  Default (no selective flags)
    1. Installs uv (and act when Docker is installed) via Homebrew if missing (skip with --no-brew)
    2. Creates a macOS .venv (auto-replaces a Windows .venv if present)
    3. Installs company_tui (editable), ruff (locked dev version), and PyInstaller
    4. Installs the git pre-push hook (./script.sh check-all; skip with --no-hook)
    5. Verifies Apple packaging tools, Docker daemon status, and GitHub Actions (act)

  Options
    --clean         recreate .venv from scratch
    --python 3.13   pin a specific CPython version when creating .venv via uv
    --no-build      skip PyInstaller installation
    --no-lint       skip ruff installation
    --no-hook       skip installing the git pre-push hook
    --no-brew       do not run Homebrew installs (uv, act)
    --build         selective mode: install build tools (used by CI)
    --lint          selective mode: install lint tools (used by CI)

EOF
            exit 0
            ;;
        *)
            printf 'Unknown option: %s\n' "$1" >&2
            exit 1
            ;;
    esac
    shift
done

if [ "$SELECTIVE" -eq 1 ]; then
    BUILD="$REQ_BUILD"
    LINT="$REQ_LINT"
    INSTALL_HOOK=0
    ENSURE_UV=0
fi

if [ -n "${CI:-}" ]; then
    INSTALL_HOOK=0
    ENSURE_UV=0
fi

ROOT="$(repo_root)"
VENV="${ROOT}/.venv"
VENV_PY="${VENV}/bin/python"

find_uv() {
    local candidate
    if command -v uv >/dev/null 2>&1; then
        command -v uv
        return 0
    fi
    for candidate in /opt/homebrew/bin/uv /usr/local/bin/uv "${HOME}/.local/bin/uv" "${HOME}/.cargo/bin/uv"; do
        if [ -x "$candidate" ]; then
            printf '%s' "$candidate"
            return 0
        fi
    done
    return 1
}

find_docker() {
    local candidate
    if command -v docker >/dev/null 2>&1; then
        command -v docker
        return 0
    fi
    for candidate in \
        /Applications/Docker.app/Contents/Resources/bin/docker \
        /usr/local/bin/docker \
        /opt/homebrew/bin/docker \
        "${HOME}/.docker/bin/docker" \
        "${HOME}/.orbstack/bin/docker"
    do
        if [ -x "$candidate" ]; then
            printf '%s' "$candidate"
            return 0
        fi
    done
    return 1
}

printf '\n[1/5] Workspace: %s\n' "$ROOT"

if [ "$CLEAN" -eq 1 ] && [ -d "$VENV" ]; then
    printf '  Removing existing .venv (--clean)\n'
    rm -rf "$VENV"
elif [ -d "$VENV" ] && [ ! -x "$VENV_PY" ] && [ -d "${VENV}/Scripts" ]; then
    printf '  Removing Windows .venv detected in checkout\n'
    rm -rf "$VENV"
fi

UV_BIN="$(find_uv || true)"
DOCKER_BIN="$(find_docker || true)"
if [ -z "$UV_BIN" ] && [ "$ENSURE_UV" -eq 1 ]; then
    if command -v brew >/dev/null 2>&1; then
        printf '[2/5] Installing uv via Homebrew...\n'
        brew install uv
        UV_BIN="$(find_uv || true)"
    else
        printf '[2/5] Homebrew not found; skipping uv install (using Python venv + pip)\n'
    fi
elif [ -n "$UV_BIN" ]; then
    printf '[2/5] uv: %s (%s)\n' "$UV_BIN" "$("$UV_BIN" --version)"
else
    printf '[2/5] Using system Python (uv skipped)\n'
fi

if [ -n "$DOCKER_BIN" ] && [ "$ENSURE_UV" -eq 1 ] && ! command -v act >/dev/null 2>&1; then
    if command -v brew >/dev/null 2>&1; then
        printf '  Installing act (local GitHub Actions runner for Docker)...\n'
        brew install act
    fi
fi

if [ -n "$UV_BIN" ]; then
    if [ ! -x "$VENV_PY" ]; then
        printf '[3/5] Creating .venv and syncing with uv...\n'
        if [ -n "$PYTHON_SPEC" ]; then
            "$UV_BIN" venv --python "$PYTHON_SPEC" "$VENV"
        else
            "$UV_BIN" venv "$VENV"
        fi
    else
        printf '[3/5] Syncing .venv with uv...\n'
    fi

    if [ -f "${ROOT}/uv.lock" ] && [ -z "$PYTHON_SPEC" ]; then
        SYNC_ARGS=(sync --frozen --inexact)
        if [ "$LINT" -eq 0 ]; then SYNC_ARGS+=(--no-dev); fi
        (cd "$ROOT" && "$UV_BIN" "${SYNC_ARGS[@]}")
    else
        PACKAGES=(-e "$ROOT")
        if [ "$LINT" -eq 1 ]; then PACKAGES+=('ruff>=0.16.6,<0.17'); fi
        "$UV_BIN" pip install --python "$VENV_PY" "${PACKAGES[@]}"
    fi

    if [ "$BUILD" -eq 1 ]; then
        printf '  Installing PyInstaller...\n'
        "$UV_BIN" pip install --python "$VENV_PY" pyinstaller
    fi
else
    if [ ! -x "$VENV_PY" ]; then
        HOST_PY="$(resolve_python || true)"
        if [ -z "$HOST_PY" ]; then
            printf '  No Python 3.11+ or uv found on PATH.\n' >&2
            printf '    brew install uv\n' >&2
            printf '    brew install python@3.13\n' >&2
            exit 1
        fi
        printf '[3/5] Creating .venv with %s...\n' "$HOST_PY"
        "$HOST_PY" -m venv "$VENV"
    else
        printf '[3/5] Updating .venv with pip...\n'
    fi

    if ! python_is_supported "$VENV_PY"; then
        printf '  %s is missing or older than Python 3.11.\n' "$VENV_PY" >&2
        exit 1
    fi

    PACKAGES=(-e "$ROOT")
    if [ "$LINT" -eq 1 ]; then PACKAGES+=('ruff>=0.16.6,<0.17'); fi
    if [ "$BUILD" -eq 1 ]; then PACKAGES+=(pyinstaller); fi

    "$VENV_PY" -m pip install --upgrade pip
    "$VENV_PY" -m pip install "${PACKAGES[@]}"
fi

if ! python_is_supported "$VENV_PY"; then
    printf '  %s is missing or older than Python 3.11.\n' "$VENV_PY" >&2
    exit 1
fi

if [ "$INSTALL_HOOK" -eq 1 ] && [ -d "${ROOT}/.git/hooks" ]; then
    printf '[4/5] Wiring git pre-push hook...\n'
    bash "${ROOT}/scripts/mac/check-all.sh" --install-hook >/dev/null
    printf '  Installed %s/.git/hooks/pre-push\n' "$ROOT"
else
    printf '[4/5] Git hook skipped\n'
fi

PY_VER="$("$VENV_PY" -c 'import sys; sys.stdout.write(".".join(map(str, sys.version_info[:3])))')"
TEXTUAL_VER="$("$VENV_PY" -c 'import textual, company_tui, sys; sys.stdout.write(textual.__version__)')"
DTI_VER="$("${VENV}/bin/dti" --version 2>/dev/null | head -n 1 || true)"

printf '[5/5] Ready: %s (Python %s, textual %s)\n\n' "${DTI_VER:-company_tui}" "$PY_VER" "$TEXTUAL_VER"

if [ -x "${VENV}/bin/ruff" ]; then
    printf '  %-14s %s\n' 'ruff:' "$("${VENV}/bin/ruff" --version)"
fi
if [ "$BUILD" -eq 1 ]; then
    PYI_VER="$("$VENV_PY" -c 'import PyInstaller, sys; sys.stdout.write(PyInstaller.__version__)' 2>/dev/null || true)"
    printf '  %-14s %s\n' 'pyinstaller:' "${PYI_VER:-missing}"
fi

for tool in pkgbuild productbuild codesign xcrun git node npm; do
    loc="$(command -v "$tool" 2>/dev/null || true)"
    if [ -n "$loc" ]; then
        printf '  %-14s %s\n' "${tool}:" "$loc"
    else
        printf '  %-14s missing\n' "${tool}:"
    fi
done

if [ -n "$DOCKER_BIN" ]; then
    if "$DOCKER_BIN" info >/dev/null 2>&1; then
        printf '  %-14s %s (daemon running)\n' 'docker:' "$DOCKER_BIN"
    else
        printf '  %-14s %s (daemon stopped - run: open -a Docker)\n' 'docker:' "$DOCKER_BIN"
    fi
else
    printf '  %-14s missing\n' 'docker:'
fi

ACT_BIN="$(command -v act 2>/dev/null || true)"
if [ -n "$ACT_BIN" ]; then
    printf '  %-14s %s\n' 'act:' "$ACT_BIN"
else
    printf '  %-14s missing (brew install act)\n' 'act:'
fi

if ! xcode-select -p >/dev/null 2>&1; then
    printf '\n  Xcode Command Line Tools not found. Install with:\n    xcode-select --install\n'
fi

printf '\n  Run app:     %s\n' "$( [ -n "$UV_BIN" ] && printf 'uv run --no-sync dti   (or .venv/bin/dti)' || printf '.venv/bin/dti' )"
printf '  Check all:   ./script.sh check-all\n'
if [ "$BUILD" -eq 1 ]; then
    printf '  Build Mac:   ./script.sh build-app && ./script.sh build-installer\n'
fi
if [ -n "$DOCKER_BIN" ]; then
    printf '  Verify Linux: ./script.sh verify-linux --start-docker\n'
fi
if [ -n "$ACT_BIN" ]; then
    printf '  Local GHA:   act -j check-linux --container-architecture linux/amd64\n'
fi
printf '\n'

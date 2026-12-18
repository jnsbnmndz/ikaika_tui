#!/usr/bin/env bash
# Freezes the app on Linux into a standalone folder that runs without Python installed.
#
#     ./script.sh build-app [--released] [--clean] [--optimize 0|1|2] [--python 3.13]
#
# Uses `--add-data VERSION:.` (POSIX colon separator, never `;`), asserts VERSION landed,
# and reports the maximum required GLIBC symbol version when objdump is available.

set -euo pipefail

# shellcheck source=scripts/linux/lib/app-version.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib/app-version.sh"

APP_NAME="dti"
ENTRY_SCRIPT="scripts/launch.py"
RELEASED=0
CLEAN=0
OPTIMIZE="0"
PYTHON_SPEC=""

while [ "$#" -gt 0 ]; do
    case "$1" in
        --released|-Released) RELEASED=1 ;;
        --clean|-Clean) CLEAN=1 ;;
        --sign|-Sign) ;;
        --optimize|-Optimize)
            shift
            OPTIMIZE="${1:-0}"
            case "$OPTIMIZE" in
                0|1|2) ;;
                *) printf 'Invalid --optimize value: %s (use 0, 1, or 2)\n' "$OPTIMIZE" >&2; exit 1 ;;
            esac
            ;;
        --python|-Python)
            shift
            PYTHON_SPEC="${1:-}"
            ;;
        --help|-h|-Help)
            cat <<'EOF'

  build-app - freeze the app on Linux into a folder that needs no Python.

  Usage
    ./script.sh build-app [--released] [--clean] [--optimize 0|1|2] [--python 3.13]

  Writes dist/dti-<version>-linux-<arch>/ and leaves build/ as scratch.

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

ROOT="$(repo_root)"
VERSION="$(read_version)"
ARCH="$(host_arch)"
KIND="$( [ "$RELEASED" -eq 1 ] && printf 'official' || printf 'debug' )"

printf '\n[1/5] Building %s %s (%s, Linux %s, -O%s)\n' "$APP_NAME" "$VERSION" "$KIND" "$ARCH" "$OPTIMIZE"

if ! command -v objdump >/dev/null 2>&1; then
    printf '  objdump (binutils) is required by PyInstaller on Linux.\n' >&2
    printf '    Install binutils with your package manager (e.g. apt install binutils).\n' >&2
    exit 1
fi

LAUNCHER=()
if [ -n "$PYTHON_SPEC" ]; then
    if ! command -v uv >/dev/null 2>&1; then
        printf '  --python %s needs uv on PATH.\n' "$PYTHON_SPEC" >&2
        exit 1
    fi
    LAUNCHER=(uv run --python "$PYTHON_SPEC" --no-project --with pyinstaller --with 'textual>=8.2,<9' -- python)
else
    PYTHON="$(resolve_python || true)"
    if [ -z "$PYTHON" ]; then
        printf '  No Python 3.11+ interpreter found.\n' >&2
        exit 1
    fi
    LAUNCHER=("$PYTHON")
fi

PYI_VER="$("${LAUNCHER[@]}" -c 'import PyInstaller, sys; sys.stdout.write(PyInstaller.__version__)' 2>/dev/null || true)"
if [ -z "$PYI_VER" ]; then
    printf '  PyInstaller is not installed in the build environment.\n' >&2
    printf '    ./script.sh setup-dev-env\n' >&2
    exit 1
fi
printf '[2/5] PyInstaller %s\n' "$PYI_VER"

OUT_NAME="${APP_NAME}-${VERSION}-linux-${ARCH}"
DIST_DIR="${ROOT}/dist"
WORK_DIR="${ROOT}/build"
STAGING_DIR="${WORK_DIR}/frozen-linux"
TARGET_DIR="${DIST_DIR}/${OUT_NAME}"

if [ "$CLEAN" -eq 1 ]; then
    rm -rf "$TARGET_DIR" "$STAGING_DIR"
fi

PYI_ARGS=(
    -m PyInstaller
    --noconfirm
    --onedir
    --console
    --name "$APP_NAME"
    --distpath "$STAGING_DIR"
    --workpath "$WORK_DIR"
    --specpath "$WORK_DIR"
    --add-data "${ROOT}/VERSION:."
    --collect-all textual
    --paths "$ROOT"
    --optimize "$OPTIMIZE"
)
if [ "$CLEAN" -eq 1 ]; then PYI_ARGS+=(--clean); fi
PYI_ARGS+=("${ROOT}/${ENTRY_SCRIPT}")

printf '[3/5] Freezing...\n'
"${LAUNCHER[@]}" "${PYI_ARGS[@]}"

FROZEN_DIR="${STAGING_DIR}/${APP_NAME}"
if [ ! -d "$FROZEN_DIR" ]; then
    printf '  PyInstaller reported success but %s is not there.\n' "$FROZEN_DIR" >&2
    exit 1
fi

rm -rf "$TARGET_DIR"
mkdir -p "$DIST_DIR"
mv "$FROZEN_DIR" "$TARGET_DIR"

BUNDLED_VER="$(find "$TARGET_DIR" -type f -name VERSION | head -n 1 || true)"
if [ -z "$BUNDLED_VER" ]; then
    printf '  VERSION did not make it into the bundle.\n' >&2
    exit 1
fi
printf '[4/5] VERSION bundled at %s\n' "${BUNDLED_VER#"${TARGET_DIR}"/}"

MAIN_BIN="${TARGET_DIR}/${APP_NAME}"
if [ ! -x "$MAIN_BIN" ]; then
    printf '  No executable %s in %s.\n' "$APP_NAME" "$TARGET_DIR" >&2
    exit 1
fi

MAX_GLIBC="$(objdump -T "$MAIN_BIN" 2>/dev/null | grep -oE 'GLIBC_[0-9]+\.[0-9]+(\.[0-9]+)?' | sort -Vu | tail -n 1 || true)"
if [ -n "$MAX_GLIBC" ]; then
    printf '  max required %s\n' "$MAX_GLIBC"
fi

SIZE_MB="$(du -sm "$TARGET_DIR" | awk '{print $1}')"
printf '[5/5] %s  (~%s MB)\n\n' "$TARGET_DIR" "$SIZE_MB"
NEXT_FLAGS=""
if [ "$RELEASED" -eq 1 ]; then NEXT_FLAGS="${NEXT_FLAGS} --released"; fi
printf '  Next: ./script.sh build-installer%s\n\n' "$NEXT_FLAGS"

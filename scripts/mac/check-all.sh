#!/usr/bin/env bash
# Runs every check a push should pass on macOS - the gate, the same locally and in CI.
#
#     ./script.sh check-all [--build] [--skip-lint] [--install-hook]
#
# A skip is REPORTED, never omitted, and an empty test discovery is FAIL (docs/pitfalls.md 3.1).

set -euo pipefail

# shellcheck source=scripts/mac/lib/app-version.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib/app-version.sh"

BUILD=0
SKIP_LINT=0
INSTALL_HOOK=0

while [ "$#" -gt 0 ]; do
    case "$1" in
        --build|-Build) BUILD=1 ;;
        --skip-lint|-SkipLint) SKIP_LINT=1 ;;
        --install-hook|-InstallHook) INSTALL_HOOK=1 ;;
        --help|-h|-Help)
            cat <<'EOF'

  check-all - every check a push should pass on macOS.

  Usage
    ./script.sh check-all [--build] [--skip-lint] [--install-hook]

  Runs unit tests, CLI checks, version consistency, secret guard, workflow guard,
  ruff lint, shell syntax check, and (with --build) freezes and starts the app.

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

if [ "$INSTALL_HOOK" -eq 1 ]; then
    HOOKS_DIR="${ROOT}/.git/hooks"
    if [ ! -d "$HOOKS_DIR" ]; then
        printf '  No .git/hooks at %s - is this a git checkout?\n' "$HOOKS_DIR" >&2
        exit 1
    fi
    HOOK="${HOOKS_DIR}/pre-push"
    cat > "$HOOK" <<'EOF'
#!/bin/sh
# Installed by scripts/mac/check-all.sh --install-hook.
# Skip once with: git push --no-verify
exec bash "$(git rev-parse --show-toplevel)/script.sh" check-all
EOF
    chmod 755 "$HOOK"
    printf '\n  Installed %s\n\n' "$HOOK"
    exit 0
fi

CHECK_NAMES=()
CHECK_STATES=()
CHECK_NOTES=()
FAILED_NAMES=()
SKIPPED_NAMES=()

add_result() {
    local name="$1"
    local state="$2"
    local note="${3:-}"
    CHECK_NAMES+=("$name")
    CHECK_STATES+=("$state")
    CHECK_NOTES+=("$note")
    if [ "$state" = "FAIL" ]; then FAILED_NAMES+=("$name"); fi
    if [ "$state" = "SKIP" ]; then SKIPPED_NAMES+=("$name"); fi
    if [ -n "$note" ]; then
        printf '  %-4s  %s  %s\n' "$state" "$name" "$note"
    else
        printf '  %-4s  %s\n' "$state" "$name"
    fi
}

printf '\n  check-all - %s\n\n' "$ROOT"

PYTHON="$(resolve_python || true)"
if [ -z "$PYTHON" ]; then
    add_result 'python' 'FAIL' 'no Python 3.11+ interpreter found'
else
    PY_VER="$("$PYTHON" -c 'import sys; sys.stdout.write(".".join(map(str, sys.version_info[:3])))')"
    add_result 'python' 'PASS' "${PY_VER} at $(basename "$(dirname "$PYTHON")")"
fi

if [ -n "$PYTHON" ]; then
    if TEXTUAL_VER="$("$PYTHON" -c 'import textual, sys; sys.stdout.write(textual.__version__)' 2>/dev/null)"; then
        add_result 'textual' 'PASS' "$TEXTUAL_VER"
    else
        add_result 'textual' 'FAIL' 'not importable - run: ./script.sh setup-dev-env'
    fi

    TEST_LOG="$(mktemp)"
    if (cd "$ROOT" && "$PYTHON" -m unittest discover -s tests -b >"$TEST_LOG" 2>&1); then
        RAN="$(grep -Eo 'Ran [0-9]+ tests?' "$TEST_LOG" | tail -n 1 || true)"
        if grep -qE 'NO TESTS RAN|Ran 0 tests' "$TEST_LOG" || [ -z "$RAN" ]; then
            add_result 'tests' 'FAIL' 'discover found no tests'
        else
            add_result 'tests' 'PASS' "$RAN"
        fi
    else
        RAN="$(grep -Eo 'Ran [0-9]+ tests?' "$TEST_LOG" | tail -n 1 || true)"
        add_result 'tests' 'FAIL' "$RAN"
        tail -n 40 "$TEST_LOG" | sed 's/^/        /'
    fi
    rm -f "$TEST_LOG"

    VER="$(read_version)"
    PYPROJ_VER="$(pyproject_version "$PYTHON")"
    LOCK_VER="$(lock_version "$PYTHON")"
    DISAGREE=()
    if [ "$PYPROJ_VER" != "$VER" ]; then DISAGREE+=("pyproject says ${PYPROJ_VER}"); fi
    if [ -n "$LOCK_VER" ] && [ "$LOCK_VER" != "$VER" ]; then DISAGREE+=("uv.lock says ${LOCK_VER}"); fi
    if [ "${#DISAGREE[@]}" -gt 0 ]; then
        add_result 'version' 'FAIL' "VERSION says ${VER}, ${DISAGREE[*]}"
    else
        add_result 'version' 'PASS' "$VER"
    fi
fi

SHARE_ENV="${ROOT}/.dti_configs/share.env"
if [ -f "$SHARE_ENV" ] && grep -Eq '^\s*(share\.cert|share\.debugCert)\s*=\s*\S' "$SHARE_ENV"; then
    add_result 'secrets' 'FAIL' 'share link set in committed share.env'
else
    add_result 'secrets' 'PASS' 'no share link in a committed file'
fi

WORKFLOW_DIR="${ROOT}/.github/workflows"
if [ ! -d "$WORKFLOW_DIR" ]; then
    add_result 'workflow calls' 'SKIP' 'no .github/workflows here'
else
    OFFENDERS="$("$PYTHON" -c '
import pathlib, re, sys
root = pathlib.Path(sys.argv[1])
found = []
for wf in sorted(root.glob("*.yml")):
    for idx, line in enumerate(wf.read_text(encoding="utf-8").splitlines(), 1):
        if re.match(r"^\s*#", line):
            continue
        if not re.search(r"script\.ps1\s+[\w-]+", line):
            continue
        if re.search(r"@\w+", line) or re.search(r"\s-\w+:", line):
            found.append(f"{wf.name}:{idx}")
sys.stdout.write(", ".join(found))
' "$WORKFLOW_DIR" 2>/dev/null || true)"
    if [ -n "$OFFENDERS" ]; then
        add_result 'workflow calls' 'FAIL' "splatted or colon-bound arguments at ${OFFENDERS}"
    else
        add_result 'workflow calls' 'PASS' 'literal tokens only'
    fi
fi

if [ "$SKIP_LINT" -eq 1 ]; then
    add_result 'ruff' 'SKIP' 'asked for with --skip-lint'
    add_result 'shell syntax' 'SKIP' 'asked for with --skip-lint'
else
    RUFF_BIN=""
    if [ -x "${ROOT}/.venv/bin/ruff" ]; then
        RUFF_BIN="${ROOT}/.venv/bin/ruff"
    elif command -v ruff >/dev/null 2>&1; then
        RUFF_BIN="$(command -v ruff)"
    fi
    if [ -z "$RUFF_BIN" ]; then
        add_result 'ruff' 'SKIP' 'not installed - ./script.sh setup-dev-env --lint'
    else
        RUFF_LOG="$(mktemp)"
        if (cd "$ROOT" && "$RUFF_BIN" check company_tui tests >"$RUFF_LOG" 2>&1); then
            add_result 'ruff' 'PASS' ''
        else
            add_result 'ruff' 'FAIL' ''
            head -n 30 "$RUFF_LOG" | sed 's/^/        /'
        fi
        rm -f "$RUFF_LOG"
    fi

    SHELL_BAD=()
    while IFS= read -r -d '' sh_file; do
        if ! bash -n "$sh_file" 2>/dev/null; then
            SHELL_BAD+=("${sh_file#"${ROOT}"/}")
        fi
    done < <(find "${ROOT}/script.sh" "${ROOT}/scripts/mac" "${ROOT}/scripts/linux" -type f -name '*.sh' -print0 2>/dev/null)
    if [ "${#SHELL_BAD[@]}" -gt 0 ]; then
        add_result 'shell syntax' 'FAIL' "${SHELL_BAD[*]}"
    else
        add_result 'shell syntax' 'PASS' 'bash -n ok'
    fi
fi

if [ "$BUILD" -eq 1 ]; then
    BUILD_LOG="$(mktemp)"
    if bash "${ROOT}/scripts/mac/build-app.sh" >"$BUILD_LOG" 2>&1; then
        VER="$(read_version)"
        ARCH="$(host_arch)"
        FROZEN="${ROOT}/dist/dti-${VER}-macos-${ARCH}/dti"
        if [ ! -x "$FROZEN" ]; then
            add_result 'build-app' 'FAIL' "froze, but ${FROZEN} is missing"
        elif STARTED="$("$FROZEN" --version 2>&1)"; then
            add_result 'build-app' 'PASS' "froze and starts - $(printf '%s' "$STARTED" | head -n 1)"
        else
            add_result 'build-app' 'FAIL' "froze, but dti does not start"
            printf '%s\n' "$STARTED" | tail -n 20 | sed 's/^/        /'
        fi
    else
        add_result 'build-app' 'FAIL' ''
        tail -n 20 "$BUILD_LOG" | sed 's/^/        /'
    fi
    rm -f "$BUILD_LOG"
else
    add_result 'build-app' 'SKIP' 'not asked for - pass --build'
fi

if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
    {
        if [ "${#FAILED_NAMES[@]}" -gt 0 ]; then
            printf '## macOS gate failed: %s\n\n' "${FAILED_NAMES[*]}"
        else
            printf '## macOS gate passed\n\n'
        fi
        printf '| | Check | Note |\n|---|---|---|\n'
        for i in "${!CHECK_NAMES[@]}"; do
            printf '| %s | %s | %s |\n' "${CHECK_STATES[$i]}" "${CHECK_NAMES[$i]}" "${CHECK_NOTES[$i]//|/\\|}"
        done
    } >> "$GITHUB_STEP_SUMMARY"
fi

printf '\n'
if [ "${#FAILED_NAMES[@]}" -gt 0 ]; then
    printf '  FAILED: %s\n\n' "${FAILED_NAMES[*]}"
    exit 1
fi
if [ "${#SKIPPED_NAMES[@]}" -gt 0 ]; then
    printf '  Passed. Skipped: %s\n\n' "${SKIPPED_NAMES[*]}"
else
    printf '  Passed - everything ran.\n\n'
fi

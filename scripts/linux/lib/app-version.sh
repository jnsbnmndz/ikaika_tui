#!/usr/bin/env bash
# Reads version metadata, detects Linux host architecture, and locates a Python 3.11+ interpreter.

set -euo pipefail

repo_root() {
    cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd
}

read_version() {
    local root file
    root="$(repo_root)"
    file="${root}/VERSION"
    if [ ! -f "$file" ]; then
        printf 'No VERSION file at %s.\n' "$file" >&2
        return 1
    fi
    head -n 1 "$file" | tr -d ' \r\n'
}

deb_version() {
    local raw="$1"
    printf '%s' "$raw" | sed 's/+/-/'
}

host_arch() {
    local raw
    raw="$(uname -m)"
    case "$raw" in
        x86_64|amd64) printf 'x86_64' ;;
        arm64|aarch64) printf 'arm64' ;;
        *) printf '%s' "$raw" ;;
    esac
}

deb_arch() {
    local arch="$1"
    case "$arch" in
        x86_64|amd64) printf 'amd64' ;;
        arm64|aarch64) printf 'arm64' ;;
        *) printf '%s' "$arch" ;;
    esac
}

python_is_supported() {
    local candidate="$1"
    [ -x "$candidate" ] || return 1
    "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1
}

resolve_python() {
    local root venv_py candidate found
    root="$(repo_root)"
    venv_py="${root}/.venv/bin/python"
    if python_is_supported "$venv_py"; then
        printf '%s' "$venv_py"
        return 0
    fi
    for candidate in \
        python3.13 \
        python3.12 \
        python3.14 \
        python3.15 \
        python3.11 \
        python3
    do
        found="$(command -v "$candidate" 2>/dev/null || true)"
        if [ -n "$found" ] && python_is_supported "$found"; then
            printf '%s' "$found"
            return 0
        fi
    done
    for candidate in \
        /opt/hostedtoolcache/Python/3.1[1-9]*/x64/bin/python3 \
        /opt/hostedtoolcache/Python/3.1[1-9]*/arm64/bin/python3
    do
        if [ -x "$candidate" ] && python_is_supported "$candidate"; then
            printf '%s' "$candidate"
            return 0
        fi
    done
    return 1
}

pyproject_version() {
    local root py
    root="$(repo_root)"
    py="$1"
    "$py" -c '
import pathlib, tomllib, sys
data = tomllib.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
sys.stdout.write(str(data.get("project", {}).get("version", "")))
' "${root}/pyproject.toml"
}

lock_version() {
    local root py
    root="$(repo_root)"
    py="$1"
    if [ ! -f "${root}/uv.lock" ]; then
        return 0
    fi
    "$py" -c '
import pathlib, tomllib, sys
pyproject = tomllib.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
name = pyproject.get("project", {}).get("name", "")
lock = tomllib.loads(pathlib.Path(sys.argv[2]).read_text(encoding="utf-8"))
for pkg in lock.get("package", []):
    if pkg.get("name") == name:
        sys.stdout.write(str(pkg.get("version", "")))
        break
' "${root}/pyproject.toml" "${root}/uv.lock"
}

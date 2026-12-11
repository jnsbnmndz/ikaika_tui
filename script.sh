#!/usr/bin/env bash
# The POSIX entry point for macOS and Linux. Commands are discovered from scripts/mac/ or
# scripts/linux/ based on uname -s, so the listing and the folder cannot disagree;
# `<command> --help` prints its switches.
#
# Mirrors script.ps1 on Windows so local builds and GitHub Actions run one script.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OS_RAW="$(uname -s)"

case "$OS_RAW" in
    Darwin)
        SCRIPTS_DIR="${ROOT_DIR}/scripts/mac"
        OS_LABEL="macOS"
        ;;
    Linux)
        SCRIPTS_DIR="${ROOT_DIR}/scripts/linux"
        OS_LABEL="Linux"
        ;;
    *)
        printf 'Unsupported OS "%s" for script.sh (supports macOS and Linux; use .\\script.ps1 on Windows).\n' "$OS_RAW" >&2
        exit 1
        ;;
esac

if [ ! -d "$SCRIPTS_DIR" ]; then
    printf 'There is no scripts folder at %s.\n' "$SCRIPTS_DIR" >&2
    exit 1
fi

list_commands() {
    local file
    for file in "$SCRIPTS_DIR"/*.sh; do
        [ -f "$file" ] || continue
        basename "$file" .sh
    done | sort
}

command_summary() {
    local file="${SCRIPTS_DIR}/$1.sh"
    local line text
    while IFS= read -r line; do
        case "$line" in
            '#!'*) continue ;;
            '#'*)
                text="${line#\#}"
                text="${text#"${text%%[![:space:]]*}"}"
                if [ -n "$text" ]; then
                    printf '%s' "$text"
                    return 0
                fi
                ;;
        esac
    done < <(head -n 6 "$file")
}

NAME="${1:-}"

if [ -z "$NAME" ] || [ "$NAME" = "help" ] || [ "$NAME" = "-h" ] || [ "$NAME" = "--help" ]; then
    printf '\n  Developer Toolbox Inventory (%s)\n' "$OS_LABEL"
    if [ -f "${ROOT_DIR}/VERSION" ]; then
        printf '  v%s\n' "$(head -n 1 "${ROOT_DIR}/VERSION" | tr -d '\r\n')"
    fi
    printf '\n'
    while IFS= read -r cmd; do
        [ -n "$cmd" ] || continue
        printf '    %-18s  %s\n' "$cmd" "$(command_summary "$cmd")"
    done < <(list_commands)
    printf '\n  ./script.sh <command> --help   for one command'\''s own switches\n\n'
    exit 0
fi

shift
TARGET="${SCRIPTS_DIR}/${NAME}.sh"
if [ ! -f "$TARGET" ]; then
    printf '\n  There is no command called '\''%s'\''.\n' "$NAME" >&2
    printf '  Commands: %s\n\n' "$(list_commands | tr '\n' ' ' | sed 's/ $//')" >&2
    exit 1
fi

exec bash "$TARGET" "$@"

#!/usr/bin/env bash
# Uninstalls __INSTALL_SLUG__ from whichever location (user Library or /Library) this script sits in.
# Leaves user settings under ~/.dti untouched.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_HOME="${HOME:-}"
START_MARK="# >>> dti PATH >>>"
END_MARK="# <<< dti PATH <<<"

strip_path_block() {
    local profile="$1"
    if [ ! -f "$profile" ] || ! grep -Fq "$START_MARK" "$profile"; then
        return 0
    fi
    local tmp
    tmp="$(mktemp)"
    awk -v start="$START_MARK" -v end="$END_MARK" '
        $0 == start { skip = 1; next }
        $0 == end { skip = 0; next }
        !skip { print }
    ' "$profile" > "$tmp"
    mv "$tmp" "$profile"
}

if [ "$SCRIPT_DIR" = "/Library/Application Support/__INSTALL_SLUG__" ]; then
    rm -f "/usr/local/bin/__COMMAND__"
    if [ -n "$TARGET_HOME" ] && [ -L "${TARGET_HOME}/.local/bin/__COMMAND__" ]; then
        rm -f "${TARGET_HOME}/.local/bin/__COMMAND__"
    fi
    rm -rf "$SCRIPT_DIR"
    printf 'Removed system __INSTALL_SLUG__. User settings in ~/.dti were left untouched.\n'
    exit 0
fi

if [ -z "$TARGET_HOME" ] || [ ! -d "$TARGET_HOME" ]; then
    printf 'Cannot resolve HOME directory.\n' >&2
    exit 1
fi

INSTALL_DIR="${TARGET_HOME}/Library/Application Support/__INSTALL_SLUG__"
BIN_DIR="${TARGET_HOME}/.local/bin"
LINK_PATH="${BIN_DIR}/__COMMAND__"

if [ -L "$LINK_PATH" ] || [ -e "$LINK_PATH" ]; then
    rm -f "$LINK_PATH"
fi

if [ -d "$INSTALL_DIR" ]; then
    rm -rf "$INSTALL_DIR"
fi

if [ ! -e "${BIN_DIR}/dti" ] && [ ! -L "${BIN_DIR}/dti" ] && \
   [ ! -e "${BIN_DIR}/dti-debug" ] && [ ! -L "${BIN_DIR}/dti-debug" ]; then
    strip_path_block "${TARGET_HOME}/.zprofile"
    strip_path_block "${TARGET_HOME}/.zshrc"
    strip_path_block "${TARGET_HOME}/.bash_profile"
    strip_path_block "${TARGET_HOME}/.bashrc"
fi

printf 'Removed __INSTALL_SLUG__. User settings in %s/.dti were left untouched.\n' "$TARGET_HOME"

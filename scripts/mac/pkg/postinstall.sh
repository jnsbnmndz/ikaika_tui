#!/usr/bin/env bash
# Symlinks __COMMAND__ into ~/.local/bin and idempotently adds ~/.local/bin to shell login profiles.

set -euo pipefail

TARGET_HOME="${2:-}"
TARGET_HOME="${TARGET_HOME%/}"
if [ -z "$TARGET_HOME" ] || [ "$TARGET_HOME" = "/" ]; then
    TARGET_HOME="${HOME:-}"
fi
if [ -z "$TARGET_HOME" ] || [ ! -d "$TARGET_HOME" ]; then
    printf 'Cannot resolve target user home directory.\n' >&2
    exit 1
fi

INSTALL_DIR="${TARGET_HOME}/Library/Application Support/__INSTALL_SLUG__"
BIN_DIR="${TARGET_HOME}/.local/bin"
mkdir -p "$BIN_DIR"
ln -sf "${INSTALL_DIR}/__COMMAND__" "${BIN_DIR}/__COMMAND__"

START_MARK="# >>> dti PATH >>>"
END_MARK="# <<< dti PATH <<<"

append_path_block() {
    local profile="$1"
    if [ -f "$profile" ] && grep -Fq "$START_MARK" "$profile"; then
        return 0
    fi
    {
        printf '\n%s\n' "$START_MARK"
        printf 'export PATH="$HOME/.local/bin:$PATH"\n'
        printf '%s\n' "$END_MARK"
    } >> "$profile"
}

append_path_block "${TARGET_HOME}/.zprofile"
if [ -f "${TARGET_HOME}/.bash_profile" ]; then
    append_path_block "${TARGET_HOME}/.bash_profile"
fi

exit 0

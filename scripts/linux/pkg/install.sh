#!/usr/bin/env bash
# Installs __INSTALL_SLUG__ per-user into XDG_DATA_HOME (~/.local/share) and symlinks
# __COMMAND__ into ~/.local/bin with no administrator privileges.

set -euo pipefail

TARGET_HOME="${HOME:-}"
if [ -z "$TARGET_HOME" ] || [ ! -d "$TARGET_HOME" ]; then
    printf 'Cannot resolve HOME directory.\n' >&2
    exit 1
fi

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_HOME="${XDG_DATA_HOME:-${TARGET_HOME}/.local/share}"
INSTALL_DIR="${DATA_HOME}/__INSTALL_SLUG__"
BIN_DIR="${TARGET_HOME}/.local/bin"

mkdir -p "$DATA_HOME" "$BIN_DIR"
rm -rf "${INSTALL_DIR}.old" 2>/dev/null || true
if [ -d "$INSTALL_DIR" ]; then
    mv "$INSTALL_DIR" "${INSTALL_DIR}.old"
fi

if mkdir -p "$INSTALL_DIR" && cp -R "${SRC_DIR}/." "$INSTALL_DIR/"; then
    chmod 755 "${INSTALL_DIR}/__COMMAND__" "${INSTALL_DIR}/uninstall.sh" 2>/dev/null || true
    ln -sf "${INSTALL_DIR}/__COMMAND__" "${BIN_DIR}/__COMMAND__"
    rm -rf "${INSTALL_DIR}.old" 2>/dev/null || true
else
    rm -rf "$INSTALL_DIR" 2>/dev/null || true
    if [ -d "${INSTALL_DIR}.old" ]; then
        mv "${INSTALL_DIR}.old" "$INSTALL_DIR"
    fi
    printf 'Failed installing __INSTALL_SLUG__ into %s.\n' "$INSTALL_DIR" >&2
    exit 1
fi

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

append_path_block "${TARGET_HOME}/.profile"
for rc in "${TARGET_HOME}/.bashrc" "${TARGET_HOME}/.zshrc"; do
    if [ -f "$rc" ]; then
        append_path_block "$rc"
    fi
done

printf 'Installed __INSTALL_SLUG__ to %s\n' "$INSTALL_DIR"
printf 'Command: %s/__COMMAND__\n' "$BIN_DIR"

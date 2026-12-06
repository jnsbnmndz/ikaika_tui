#!/usr/bin/env bash
# Links __COMMAND__ onto PATH for whichever domain macOS Installer unpacked into:
# system installs ($2 = "/") link into /usr/local/bin; per-user installs ($2 = "/Users/<name>")
# link into ~/.local/bin and idempotently add ~/.local/bin to zsh/bash login and interactive profiles.

set -euo pipefail

DEST="${2:-}"
DEST="${DEST%/}"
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

if [ -z "$DEST" ] || [ "$DEST" = "/" ]; then
    INSTALL_DIR="/Library/Application Support/__INSTALL_SLUG__"
    if [ ! -x "${INSTALL_DIR}/__COMMAND__" ] && [ -n "${HOME:-}" ] && [ -x "${HOME}/Library/Application Support/__INSTALL_SLUG__/__COMMAND__" ]; then
        DEST="${HOME%/}"
        INSTALL_DIR="${DEST}/Library/Application Support/__INSTALL_SLUG__"
    else
        mkdir -p /usr/local/bin
        ln -sf "${INSTALL_DIR}/__COMMAND__" "/usr/local/bin/__COMMAND__"
        if [ -n "${HOME:-}" ] && [ -L "${HOME}/.local/bin/__COMMAND__" ]; then
            ln -sf "${INSTALL_DIR}/__COMMAND__" "${HOME}/.local/bin/__COMMAND__"
            if [ "$(id -u)" -eq 0 ] && [ -d "${HOME}" ]; then
                OWNER="$(stat -f '%u:%g' "${HOME}" 2>/dev/null || true)"
                if [ -n "$OWNER" ]; then
                    chown -h "$OWNER" "${HOME}/.local/bin/__COMMAND__" 2>/dev/null || true
                fi
            fi
        fi
        exit 0
    fi
fi

INSTALL_DIR="${DEST}/Library/Application Support/__INSTALL_SLUG__"
BIN_DIR="${DEST}/.local/bin"
mkdir -p "$BIN_DIR"
ln -sf "${INSTALL_DIR}/__COMMAND__" "${BIN_DIR}/__COMMAND__"

append_path_block "${DEST}/.zprofile"
append_path_block "${DEST}/.zshrc"
if [ -f "${DEST}/.bash_profile" ]; then
    append_path_block "${DEST}/.bash_profile"
fi
if [ -f "${DEST}/.bashrc" ]; then
    append_path_block "${DEST}/.bashrc"
fi

if [ "$(id -u)" -eq 0 ] && [ -d "$DEST" ]; then
    OWNER="$(stat -f '%u:%g' "$DEST" 2>/dev/null || true)"
    if [ -n "$OWNER" ]; then
        chown -h "$OWNER" "${BIN_DIR}/__COMMAND__" 2>/dev/null || true
        chown "$OWNER" "$BIN_DIR" "${DEST}/.zprofile" "${DEST}/.zshrc" 2>/dev/null || true
    fi
fi

exit 0

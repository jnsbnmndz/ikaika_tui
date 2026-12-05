#!/usr/bin/env bash
# Removes any previous installation of __INSTALL_SLUG__ before unpacking the new payload,
# so files removed between releases never linger under _internal/.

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
if [ -d "$INSTALL_DIR" ]; then
    rm -rf "$INSTALL_DIR"
fi

exit 0

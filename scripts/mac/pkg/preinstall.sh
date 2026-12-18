#!/usr/bin/env bash
# Removes any previous installation of __INSTALL_SLUG__ in the exact domain macOS Installer
# is unpacking into ($2 = "/" for system install, or $2 = "/Users/<name>" for user install),
# so files removed between releases never linger under _internal/.

set -euo pipefail

DEST="${2:-}"
DEST="${DEST%/}"
if [ -z "$DEST" ] || [ "$DEST" = "/" ]; then
    INSTALL_DIR="/Library/Application Support/__INSTALL_SLUG__"
else
    INSTALL_DIR="${DEST}/Library/Application Support/__INSTALL_SLUG__"
fi

if [ -d "$INSTALL_DIR" ]; then
    rm -rf "$INSTALL_DIR"
fi

exit 0

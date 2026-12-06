#!/usr/bin/env bash
# Packages a frozen macOS build into a per-user .pkg installer (no sudo) and a portable .tar.gz.
#
#     ./script.sh build-installer [--released] [--sign] [--notarize]
#
# Mirrors installer.nsi: a debug build installs beside the release build as `dti-debug`
# under ~/Library/Application Support/dti-debug without replacing the release copy.

set -euo pipefail

# shellcheck source=scripts/mac/lib/app-version.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib/app-version.sh"
# shellcheck source=scripts/mac/lib/signing.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib/signing.sh"

APP_NAME="dti"
APP_TITLE="Developer Toolbox Inventory"
RELEASED=0
SIGN=0
NOTARIZE=0

while [ "$#" -gt 0 ]; do
    case "$1" in
        --released|-Released) RELEASED=1 ;;
        --sign|-Sign) SIGN=1 ;;
        --notarize|-Notarize) NOTARIZE=1 ;;
        --help|-h|-Help)
            cat <<'EOF'

  build-installer - package a frozen macOS build into a per-user .pkg and .tar.gz.

  Usage
    ./script.sh build-installer [--released] [--sign] [--notarize]

  Installs under ~/Library/Application Support/dti (or dti-debug) with a symlink
  in ~/.local/bin, requiring no administrator prompt.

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
PKG_VER="$(pkg_version "$VERSION")"
ARCH="$(host_arch)"
KIND="$( [ "$RELEASED" -eq 1 ] && printf 'official' || printf 'debug' )"

if [ "$RELEASED" -eq 1 ]; then
    INSTALL_SLUG="$APP_NAME"
    COMMAND="$APP_NAME"
    DISPLAY_NAME="$APP_TITLE"
    PKG_ID="com.dti.toolbox"
    SUFFIX="-released"
else
    INSTALL_SLUG="${APP_NAME}-debug"
    COMMAND="${APP_NAME}-debug"
    DISPLAY_NAME="${APP_TITLE} (debug)"
    PKG_ID="com.dti.toolbox.debug"
    SUFFIX=""
fi

printf '\n[1/5] Packaging %s %s (%s, macOS %s)\n' "$DISPLAY_NAME" "$VERSION" "$KIND" "$ARCH"

for tool in pkgbuild productbuild tar; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        printf '  %s is not installed on this machine.\n' "$tool" >&2
        exit 1
    fi
done

SOURCE_DIR="${ROOT}/dist/${APP_NAME}-${VERSION}-macos-${ARCH}"
if [ ! -x "${SOURCE_DIR}/${APP_NAME}" ]; then
    printf '  No frozen build at %s.\n' "$SOURCE_DIR" >&2
    printf '    ./script.sh build-app%s\n' "$( [ "$RELEASED" -eq 1 ] && printf ' --released' || true )" >&2
    exit 1
fi
printf '[2/5] Source: %s\n' "$SOURCE_DIR"

WORK="${ROOT}/build/pkg-${INSTALL_SLUG}"
PKG_ROOT="${WORK}/root"
PKG_SCRIPTS="${WORK}/scripts"
INSTALL_DEST="${PKG_ROOT}/Library/Application Support/${INSTALL_SLUG}"
PKG_TMPL_DIR="${ROOT}/scripts/mac/pkg"

rm -rf "$WORK"
mkdir -p "$INSTALL_DEST" "$PKG_SCRIPTS"
cp -R "${SOURCE_DIR}/." "$INSTALL_DEST/"

if [ "$COMMAND" != "$APP_NAME" ]; then
    mv "${INSTALL_DEST}/${APP_NAME}" "${INSTALL_DEST}/${COMMAND}"
fi

sed \
    -e "s|__INSTALL_SLUG__|${INSTALL_SLUG}|g" \
    -e "s|__COMMAND__|${COMMAND}|g" \
    "${PKG_TMPL_DIR}/uninstall.sh" > "${INSTALL_DEST}/uninstall.sh"
chmod 755 "${INSTALL_DEST}/uninstall.sh"

sed \
    -e "s|__INSTALL_SLUG__|${INSTALL_SLUG}|g" \
    "${PKG_TMPL_DIR}/preinstall.sh" > "${PKG_SCRIPTS}/preinstall"
sed \
    -e "s|__INSTALL_SLUG__|${INSTALL_SLUG}|g" \
    -e "s|__COMMAND__|${COMMAND}|g" \
    "${PKG_TMPL_DIR}/postinstall.sh" > "${PKG_SCRIPTS}/postinstall"
chmod 755 "${PKG_SCRIPTS}/preinstall" "${PKG_SCRIPTS}/postinstall"

COMP_PKG="${WORK}/${INSTALL_SLUG}-component.pkg"
DIST_XML="${WORK}/distribution.xml"
OUT_BASE="${APP_NAME}-${VERSION}-macos-${ARCH}${SUFFIX}"
RAW_PKG="${WORK}/${OUT_BASE}-unsigned.pkg"
OUT_PKG="${ROOT}/dist/${OUT_BASE}.pkg"
OUT_TAR="${ROOT}/dist/${OUT_BASE}.tar.gz"

printf '[3/5] Building per-user .pkg...\n'
pkgbuild \
    --root "$PKG_ROOT" \
    --scripts "$PKG_SCRIPTS" \
    --identifier "$PKG_ID" \
    --version "$PKG_VER" \
    --install-location "/" \
    "$COMP_PKG" >/dev/null

HOST_ARCHS="$ARCH"
if [ "$ARCH" = "x86_64" ]; then
    HOST_ARCHS="x86_64,arm64"
fi

sed \
    -e "s|__TITLE__|${DISPLAY_NAME} ${VERSION}|g" \
    -e "s|__PKG_ID__|${PKG_ID}|g" \
    -e "s|__PKG_VER__|${PKG_VER}|g" \
    -e "s|__COMP_PKG__|${INSTALL_SLUG}-component.pkg|g" \
    -e "s|__HOST_ARCHS__|${HOST_ARCHS}|g" \
    "${PKG_TMPL_DIR}/distribution.xml.tmpl" > "$DIST_XML"

productbuild \
    --distribution "$DIST_XML" \
    --package-path "$WORK" \
    "$RAW_PKG" >/dev/null

if [ "$SIGN" -eq 1 ]; then
    sign_pkg "$RAW_PKG" "$OUT_PKG" "${APPLE_INSTALLER_IDENTITY:-}"
else
    mv "$RAW_PKG" "$OUT_PKG"
fi

if [ "$NOTARIZE" -eq 1 ]; then
    notarize_pkg "$OUT_PKG"
fi

printf '[4/5] Building portable .tar.gz...\n'
TAR_STAGE="${WORK}/tar-stage/${OUT_BASE}"
mkdir -p "$TAR_STAGE"
cp -R "${INSTALL_DEST}/." "$TAR_STAGE/"
tar -C "${WORK}/tar-stage" -czf "$OUT_TAR" "$OUT_BASE"

PKG_SIZE="$(du -sm "$OUT_PKG" | awk '{print $1}')"
TAR_SIZE="$(du -sm "$OUT_TAR" | awk '{print $1}')"
printf '[5/5] %s  (~%s MB)\n' "$OUT_PKG" "$PKG_SIZE"
printf '      %s  (~%s MB)\n\n' "$OUT_TAR" "$TAR_SIZE"

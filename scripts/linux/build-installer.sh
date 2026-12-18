#!/usr/bin/env bash
# Packages a frozen Linux build into a per-user .tar.gz bundle (+ .sha256) and optional .deb.
#
#     ./script.sh build-installer [--released] [--deb] [--sign]
#
# Mirrors installer.nsi and macOS packaging: a debug build installs beside the release build
# as `dti-debug` under ~/.local/share/dti-debug without replacing the release copy.

set -euo pipefail

# shellcheck source=scripts/linux/lib/app-version.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib/app-version.sh"
# shellcheck source=scripts/linux/lib/signing.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib/signing.sh"

APP_NAME="dti"
APP_TITLE="Developer Toolbox Inventory"
RELEASED=0
BUILD_DEB=0
SIGN=0

while [ "$#" -gt 0 ]; do
    case "$1" in
        --released|-Released) RELEASED=1 ;;
        --deb|-Deb) BUILD_DEB=1 ;;
        --sign|-Sign) SIGN=1 ;;
        --help|-h|-Help)
            cat <<'EOF'

  build-installer - package a frozen Linux build into .tar.gz (+ .sha256) and optional .deb.

  Usage
    ./script.sh build-installer [--released] [--deb] [--sign]

  The .tar.gz bundle ships with install.sh and uninstall.sh targeting
  ~/.local/share/dti (or dti-debug) with a symlink in ~/.local/bin (no sudo).
  --deb also builds a Debian/Ubuntu package when dpkg-deb is installed.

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
DEB_VER="$(deb_version "$VERSION")"
ARCH="$(host_arch)"
DEB_ARCH="$(deb_arch "$ARCH")"
KIND="$( [ "$RELEASED" -eq 1 ] && printf 'official' || printf 'debug' )"

if [ "$RELEASED" -eq 1 ]; then
    INSTALL_SLUG="$APP_NAME"
    COMMAND="$APP_NAME"
    DISPLAY_NAME="$APP_TITLE"
    SUFFIX="-released"
else
    INSTALL_SLUG="${APP_NAME}-debug"
    COMMAND="${APP_NAME}-debug"
    DISPLAY_NAME="${APP_TITLE} (debug)"
    SUFFIX=""
fi

printf '\n[1/4] Packaging %s %s (%s, Linux %s)\n' "$DISPLAY_NAME" "$VERSION" "$KIND" "$ARCH"

if ! command -v tar >/dev/null 2>&1; then
    printf '  tar is not installed on this machine.\n' >&2
    exit 1
fi

SOURCE_DIR="${ROOT}/dist/${APP_NAME}-${VERSION}-linux-${ARCH}"
if [ ! -x "${SOURCE_DIR}/${APP_NAME}" ]; then
    printf '  No frozen build at %s.\n' "$SOURCE_DIR" >&2
    printf '    ./script.sh build-app%s\n' "$( [ "$RELEASED" -eq 1 ] && printf ' --released' || true )" >&2
    exit 1
fi
printf '[2/4] Source: %s\n' "$SOURCE_DIR"

WORK="${ROOT}/build/pkg-linux-${INSTALL_SLUG}"
OUT_BASE="${APP_NAME}-${VERSION}-linux-${ARCH}${SUFFIX}"
TAR_STAGE="${WORK}/tar/${OUT_BASE}"
PKG_TMPL_DIR="${ROOT}/scripts/linux/pkg"
OUT_TAR="${ROOT}/dist/${OUT_BASE}.tar.gz"

rm -rf "$WORK"
mkdir -p "$TAR_STAGE"
cp -R "${SOURCE_DIR}/." "$TAR_STAGE/"

if [ "$COMMAND" != "$APP_NAME" ]; then
    mv "${TAR_STAGE}/${APP_NAME}" "${TAR_STAGE}/${COMMAND}"
fi
chmod 755 "${TAR_STAGE}/${COMMAND}"

sed \
    -e "s|__INSTALL_SLUG__|${INSTALL_SLUG}|g" \
    -e "s|__COMMAND__|${COMMAND}|g" \
    "${PKG_TMPL_DIR}/install.sh" > "${TAR_STAGE}/install.sh"
sed \
    -e "s|__INSTALL_SLUG__|${INSTALL_SLUG}|g" \
    -e "s|__COMMAND__|${COMMAND}|g" \
    "${PKG_TMPL_DIR}/uninstall.sh" > "${TAR_STAGE}/uninstall.sh"
chmod 755 "${TAR_STAGE}/install.sh" "${TAR_STAGE}/uninstall.sh"

printf '[3/4] Building portable .tar.gz...\n'
COPYFILE_DISABLE=1 tar -C "${WORK}/tar" -czf "$OUT_TAR" "$OUT_BASE"
write_sha256 "$OUT_TAR"
if [ "$SIGN" -eq 1 ]; then
    gpg_sign "$OUT_TAR" "${GPG_SIGNING_KEY:-}"
fi

OUT_DEB=""
if [ "$BUILD_DEB" -eq 1 ]; then
    if command -v dpkg-deb >/dev/null 2>&1; then
        DEB_ROOT="${WORK}/deb"
        DEB_OPT="${DEB_ROOT}/opt/${INSTALL_SLUG}"
        mkdir -p "${DEB_ROOT}/DEBIAN" "$DEB_OPT" "${DEB_ROOT}/usr/local/bin"
        cp -R "${TAR_STAGE}/." "$DEB_OPT/"
        rm -f "${DEB_OPT}/install.sh" "${DEB_OPT}/uninstall.sh"
        ln -sf "/opt/${INSTALL_SLUG}/${COMMAND}" "${DEB_ROOT}/usr/local/bin/${COMMAND}"

        INSTALLED_KB="$(du -sk "$DEB_OPT" | awk '{print $1}')"
        sed \
            -e "s|__PACKAGE__|${INSTALL_SLUG}|g" \
            -e "s|__VERSION__|${DEB_VER}|g" \
            -e "s|__ARCH__|${DEB_ARCH}|g" \
            -e "s|__INSTALLED_SIZE__|${INSTALLED_KB}|g" \
            -e "s|__DESCRIPTION__|${DISPLAY_NAME}|g" \
            "${PKG_TMPL_DIR}/control.tmpl" > "${DEB_ROOT}/DEBIAN/control"

        OUT_DEB="${ROOT}/dist/${INSTALL_SLUG}_${DEB_VER}_${DEB_ARCH}.deb"
        dpkg-deb --root-owner-group --build "$DEB_ROOT" "$OUT_DEB" >/dev/null
        write_sha256 "$OUT_DEB"
        if [ "$SIGN" -eq 1 ]; then
            gpg_sign "$OUT_DEB" "${GPG_SIGNING_KEY:-}"
        fi
    else
        printf '  dpkg-deb not found; skipping .deb build\n' >&2
    fi
fi

TAR_SIZE="$(du -sm "$OUT_TAR" | awk '{print $1}')"
printf '[4/4] %s  (~%s MB)\n' "$OUT_TAR" "$TAR_SIZE"
if [ -n "$OUT_DEB" ]; then
    DEB_SIZE="$(du -sm "$OUT_DEB" | awk '{print $1}')"
    printf '      %s  (~%s MB)\n' "$OUT_DEB" "$DEB_SIZE"
fi
printf '\n'

#!/usr/bin/env bash
# Code-signs Mach-O bundles (ad-hoc or Developer ID) and optionally notarizes macOS packages.
#
# Ad-hoc signing (`codesign -s -`) is mandatory on Apple Silicon: unsigned arm64 Mach-O
# binaries are terminated by the kernel with SIGKILL.

set -euo pipefail

is_macho() {
    local file="$1"
    file -b "$file" 2>/dev/null | grep -q 'Mach-O'
}

codesign_bundle() {
    local bundle_dir="$1"
    local main_bin="$2"
    local identity="${3:-}"
    local mode="ad-hoc"
    local args=(--force)

    if [ -n "$identity" ] && [ "$identity" != "-" ]; then
        mode="Developer ID (${identity})"
        args+=(--options runtime --timestamp --sign "$identity")
    else
        args+=(--sign -)
    fi

    if ! command -v codesign >/dev/null 2>&1; then
        printf '  codesign not found; skipping signing\n' >&2
        return 0
    fi

    local target
    while IFS= read -r -d '' target; do
        [ "$target" = "$main_bin" ] && continue
        if is_macho "$target"; then
            codesign "${args[@]}" "$target" >/dev/null 2>&1
        fi
    done < <(find "$bundle_dir" -type f -print0)

    codesign "${args[@]}" "$main_bin" >/dev/null 2>&1
    codesign --verify --strict "$main_bin" >/dev/null 2>&1
    printf '  signed bundle (%s)\n' "$mode"
}

sign_pkg() {
    local input_pkg="$1"
    local output_pkg="$2"
    local identity="${3:-}"

    if [ -z "$identity" ]; then
        printf '  installer is UNSIGNED (APPLE_INSTALLER_IDENTITY not set)\n'
        if [ "$input_pkg" != "$output_pkg" ]; then
            mv "$input_pkg" "$output_pkg"
        fi
        return 0
    fi

    if ! command -v productsign >/dev/null 2>&1; then
        printf '  productsign not found; leaving installer unsigned\n' >&2
        if [ "$input_pkg" != "$output_pkg" ]; then
            mv "$input_pkg" "$output_pkg"
        fi
        return 0
    fi

    productsign --sign "$identity" "$input_pkg" "$output_pkg"
    rm -f "$input_pkg"
    printf '  signed installer with %s\n' "$identity"
}

notarize_pkg() {
    local pkg_path="$1"

    if ! command -v xcrun >/dev/null 2>&1; then
        printf '  xcrun not found; skipping notarization\n' >&2
        return 1
    fi

    if [ -n "${APPLE_NOTARY_PROFILE:-}" ]; then
        xcrun notarytool submit "$pkg_path" --keychain-profile "$APPLE_NOTARY_PROFILE" --wait
    elif [ -n "${APPLE_NOTARY_KEY_PATH:-}" ] && [ -n "${APPLE_NOTARY_KEY_ID:-}" ] && [ -n "${APPLE_NOTARY_ISSUER_ID:-}" ]; then
        xcrun notarytool submit "$pkg_path" \
            --key "$APPLE_NOTARY_KEY_PATH" \
            --key-id "$APPLE_NOTARY_KEY_ID" \
            --issuer "$APPLE_NOTARY_ISSUER_ID" \
            --wait
    else
        printf '  notarization credentials not set (APPLE_NOTARY_PROFILE or APPLE_NOTARY_KEY_*); skipping\n'
        return 0
    fi

    xcrun stapler staple "$pkg_path"
    printf '  notarized and stapled %s\n' "$(basename "$pkg_path")"
}

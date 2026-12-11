#!/usr/bin/env bash
# Writes SHA-256 checksums and optional GPG detached signatures for Linux release artifacts.

set -euo pipefail

write_sha256() {
    local target="$1"
    local dir base out
    dir="$(dirname "$target")"
    base="$(basename "$target")"
    out="${target}.sha256"

    if command -v sha256sum >/dev/null 2>&1; then
        (cd "$dir" && sha256sum "$base") > "$out"
    elif command -v shasum >/dev/null 2>&1; then
        (cd "$dir" && shasum -a 256 "$base") > "$out"
    else
        printf '  neither sha256sum nor shasum found; skipping checksum for %s\n' "$base" >&2
        return 0
    fi
    printf '  checksum: %s\n' "$out"
}

gpg_sign() {
    local target="$1"
    local key_id="${2:-}"

    if [ -z "$key_id" ]; then
        printf '  GPG_SIGNING_KEY not set; leaving %s unsigned\n' "$(basename "$target")"
        return 0
    fi

    if ! command -v gpg >/dev/null 2>&1; then
        printf '  gpg not found; leaving %s unsigned\n' "$(basename "$target")" >&2
        return 0
    fi

    gpg --batch --yes --armor --detach-sign --local-user "$key_id" \
        --output "${target}.asc" "$target"
    printf '  signed: %s.asc\n' "$target"
}

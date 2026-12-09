#!/usr/bin/env bash
# Links __COMMAND__ onto PATH for whichever domain macOS Installer unpacked into:
# system installs ($2 = "/") link into /usr/local/bin; per-user installs ($2 = "/Users/<name>")
# link into ~/.local/bin and idempotently add ~/.local/bin to every available shell profile
# (POSIX sh/dash/ash, zsh, bash, ksh/mksh, csh/tcsh, fish, pwsh, nushell, elvish, xonsh).

set -euo pipefail

DEST="${2:-}"
DEST="${DEST%/}"
START_MARK="# >>> dti PATH >>>"
END_MARK="# <<< dti PATH <<<"

TOUCHED_DIRS=()
TOUCHED_FILES=()

ensure_dir() {
    local dir="$1"
    if [ -d "$dir" ]; then
        return 0
    fi
    local parent
    parent="$(dirname "$dir")"
    if [ "$parent" != "$dir" ]; then
        ensure_dir "$parent"
    fi
    mkdir -p "$dir"
    TOUCHED_DIRS+=("$dir")
}

append_block() {
    local profile="$1"
    local body="$2"
    ensure_dir "$(dirname "$profile")"
    if [ -f "$profile" ] && grep -Fq "$START_MARK" "$profile"; then
        return 0
    fi
    {
        printf '\n%s\n' "$START_MARK"
        printf '%s\n' "$body"
        printf '%s\n' "$END_MARK"
    } >> "$profile"
    TOUCHED_FILES+=("$profile")
}

write_dropin() {
    local target="$1"
    local body="$2"
    ensure_dir "$(dirname "$target")"
    {
        printf '%s\n' "$START_MARK"
        printf '%s\n' "$body"
        printf '%s\n' "$END_MARK"
    } > "$target"
    TOUCHED_FILES+=("$target")
}

has_shell() {
    local name="$1"
    local dir
    if command -v "$name" >/dev/null 2>&1; then
        return 0
    fi
    for dir in /bin /usr/bin /usr/local/bin /opt/homebrew/bin /opt/local/bin "${DEST}/.local/bin" "${DEST}/.cargo/bin"; do
        if [ -x "${dir}/${name}" ]; then
            return 0
        fi
    done
    if [ -r /etc/shells ] && grep -Eq "(^|/)${name}$" /etc/shells 2>/dev/null; then
        return 0
    fi
    case "${SHELL:-}" in
        *"/${name}") return 0 ;;
    esac
    return 1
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
ensure_dir "$BIN_DIR"
ln -sf "${INSTALL_DIR}/__COMMAND__" "${BIN_DIR}/__COMMAND__"

CONFIG_HOME="${DEST}/.config"
if [ -n "${XDG_CONFIG_HOME:-}" ]; then
    case "$XDG_CONFIG_HOME" in
        "${DEST}"/*) CONFIG_HOME="${XDG_CONFIG_HOME%/}" ;;
    esac
fi

ZDOT="${DEST}"
if [ -n "${ZDOTDIR:-}" ]; then
    case "$ZDOTDIR" in
        "${DEST}"/*) ZDOT="${ZDOTDIR%/}" ;;
    esac
fi

POSIX_BODY='case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) export PATH="$HOME/.local/bin:$PATH" ;;
esac'

CSH_BODY='if ( $?PATH ) then
    if ( ":${PATH}:" !~ *":${HOME}/.local/bin:"* ) setenv PATH "${HOME}/.local/bin:${PATH}"
else
    setenv PATH "${HOME}/.local/bin"
endif'

FISH_BODY='if test -d "$HOME/.local/bin"
    if type -q fish_add_path
        fish_add_path -g "$HOME/.local/bin"
    else if not contains -- "$HOME/.local/bin" $PATH
        set -gx PATH "$HOME/.local/bin" $PATH
    end
end'

PWSH_BODY='$__dtiBin = Join-Path $HOME '\''.local/bin'\''
if (($env:PATH -split [IO.Path]::PathSeparator) -notcontains $__dtiBin) {
    $env:PATH = "$__dtiBin$([IO.Path]::PathSeparator)$env:PATH"
}
Remove-Variable __dtiBin -ErrorAction SilentlyContinue'

NU_BODY='$env.PATH = ($env.PATH | prepend ($env.HOME | path join ".local" "bin") | uniq)'

ELVISH_BODY='if (not (has-value $paths ~/.local/bin)) { set paths = [~/.local/bin $@paths] }'

XONSH_BODY='if f"{$HOME}/.local/bin" not in $PATH:
    $PATH.insert(0, f"{$HOME}/.local/bin")'

append_block "${DEST}/.profile" "$POSIX_BODY"

if has_shell zsh || [ -f "${ZDOT}/.zprofile" ] || [ -f "${ZDOT}/.zshrc" ]; then
    append_block "${ZDOT}/.zprofile" "$POSIX_BODY"
    append_block "${ZDOT}/.zshrc" "$POSIX_BODY"
    if [ "$ZDOT" != "$DEST" ]; then
        append_block "${DEST}/.zprofile" "$POSIX_BODY"
        append_block "${DEST}/.zshrc" "$POSIX_BODY"
    fi
fi

if has_shell bash || [ -f "${DEST}/.bashrc" ] || [ -f "${DEST}/.bash_profile" ] || [ -f "${DEST}/.bash_login" ]; then
    append_block "${DEST}/.bashrc" "$POSIX_BODY"
    if [ -f "${DEST}/.bash_profile" ]; then
        append_block "${DEST}/.bash_profile" "$POSIX_BODY"
    elif [ -f "${DEST}/.bash_login" ]; then
        append_block "${DEST}/.bash_login" "$POSIX_BODY"
    fi
fi

if has_shell ksh || has_shell oksh || [ -f "${DEST}/.kshrc" ]; then
    append_block "${DEST}/.kshrc" "$POSIX_BODY"
fi

if has_shell mksh || [ -f "${DEST}/.mkshrc" ]; then
    append_block "${DEST}/.mkshrc" "$POSIX_BODY"
fi

if has_shell tcsh || has_shell csh || [ -f "${DEST}/.tcshrc" ] || [ -f "${DEST}/.cshrc" ]; then
    append_block "${DEST}/.cshrc" "$CSH_BODY"
    if [ -f "${DEST}/.tcshrc" ]; then
        append_block "${DEST}/.tcshrc" "$CSH_BODY"
    fi
fi

if has_shell fish || [ -d "${CONFIG_HOME}/fish" ]; then
    write_dropin "${CONFIG_HOME}/fish/conf.d/dti.fish" "$FISH_BODY"
fi

if has_shell pwsh || [ -d "${CONFIG_HOME}/powershell" ]; then
    append_block "${CONFIG_HOME}/powershell/profile.ps1" "$PWSH_BODY"
fi

NU_MAC_DIR="${DEST}/Library/Application Support/nushell"
if has_shell nu || [ -d "$NU_MAC_DIR" ] || [ -d "${CONFIG_HOME}/nushell" ]; then
    if [ -d "${CONFIG_HOME}/nushell" ] || [ -n "${XDG_CONFIG_HOME:-}" ]; then
        append_block "${CONFIG_HOME}/nushell/env.nu" "$NU_BODY"
    fi
    if has_shell nu || [ -d "$NU_MAC_DIR" ]; then
        append_block "${NU_MAC_DIR}/env.nu" "$NU_BODY"
    fi
fi

if has_shell elvish || [ -d "${CONFIG_HOME}/elvish" ]; then
    append_block "${CONFIG_HOME}/elvish/rc.elv" "$ELVISH_BODY"
fi

if has_shell xonsh || [ -d "${CONFIG_HOME}/xonsh" ] || [ -f "${DEST}/.xonshrc" ]; then
    if [ -f "${DEST}/.xonshrc" ]; then
        append_block "${DEST}/.xonshrc" "$XONSH_BODY"
    else
        append_block "${CONFIG_HOME}/xonsh/rc.xsh" "$XONSH_BODY"
    fi
fi

if [ "$(id -u)" -eq 0 ] && [ -d "$DEST" ]; then
    OWNER="$(stat -f '%u:%g' "$DEST" 2>/dev/null || true)"
    if [ -n "$OWNER" ]; then
        chown -h "$OWNER" "${BIN_DIR}/__COMMAND__" 2>/dev/null || true
        if [ "${#TOUCHED_DIRS[@]}" -gt 0 ]; then
            chown "$OWNER" "${TOUCHED_DIRS[@]}" 2>/dev/null || true
        fi
        if [ "${#TOUCHED_FILES[@]}" -gt 0 ]; then
            chown "$OWNER" "${TOUCHED_FILES[@]}" 2>/dev/null || true
        fi
    fi
fi

exit 0

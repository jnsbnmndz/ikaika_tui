#!/usr/bin/env bash
# Installs __INSTALL_SLUG__ per-user into XDG_DATA_HOME (~/.local/share), symlinks
# __COMMAND__ into ~/.local/bin with no administrator privileges, and adds ~/.local/bin
# to every available shell profile (sh/dash/ash, bash, zsh, ksh/mksh, csh/tcsh, fish,
# pwsh, nushell, elvish, xonsh).

set -euo pipefail

TARGET_HOME="${HOME:-}"
if [ -z "$TARGET_HOME" ] || [ ! -d "$TARGET_HOME" ]; then
    printf 'Cannot resolve HOME directory.\n' >&2
    exit 1
fi

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_HOME="${XDG_DATA_HOME:-${TARGET_HOME}/.local/share}"
CONFIG_HOME="${XDG_CONFIG_HOME:-${TARGET_HOME}/.config}"
ZDOT="${ZDOTDIR:-${TARGET_HOME}}"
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

append_block() {
    local profile="$1"
    local body="$2"
    mkdir -p "$(dirname "$profile")"
    if [ -f "$profile" ] && grep -Fq "$START_MARK" "$profile"; then
        return 0
    fi
    {
        printf '\n%s\n' "$START_MARK"
        printf '%s\n' "$body"
        printf '%s\n' "$END_MARK"
    } >> "$profile"
}

write_dropin() {
    local target="$1"
    local body="$2"
    mkdir -p "$(dirname "$target")"
    {
        printf '%s\n' "$START_MARK"
        printf '%s\n' "$body"
        printf '%s\n' "$END_MARK"
    } > "$target"
}

has_shell() {
    local name="$1"
    local dir
    if command -v "$name" >/dev/null 2>&1; then
        return 0
    fi
    for dir in /bin /usr/bin /usr/local/bin /snap/bin /home/linuxbrew/.linuxbrew/bin "${TARGET_HOME}/.local/bin" "${TARGET_HOME}/.cargo/bin"; do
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

append_block "${TARGET_HOME}/.profile" "$POSIX_BODY"

if has_shell bash || [ -f "${TARGET_HOME}/.bashrc" ] || [ -f "${TARGET_HOME}/.bash_profile" ] || [ -f "${TARGET_HOME}/.bash_login" ]; then
    append_block "${TARGET_HOME}/.bashrc" "$POSIX_BODY"
    if [ -f "${TARGET_HOME}/.bash_profile" ]; then
        append_block "${TARGET_HOME}/.bash_profile" "$POSIX_BODY"
    elif [ -f "${TARGET_HOME}/.bash_login" ]; then
        append_block "${TARGET_HOME}/.bash_login" "$POSIX_BODY"
    fi
fi

if has_shell zsh || [ -f "${ZDOT}/.zprofile" ] || [ -f "${ZDOT}/.zshrc" ]; then
    append_block "${ZDOT}/.zprofile" "$POSIX_BODY"
    append_block "${ZDOT}/.zshrc" "$POSIX_BODY"
    if [ "$ZDOT" != "$TARGET_HOME" ]; then
        append_block "${TARGET_HOME}/.zprofile" "$POSIX_BODY"
        append_block "${TARGET_HOME}/.zshrc" "$POSIX_BODY"
    fi
fi

if has_shell ksh || has_shell oksh || [ -f "${TARGET_HOME}/.kshrc" ]; then
    append_block "${TARGET_HOME}/.kshrc" "$POSIX_BODY"
fi

if has_shell mksh || [ -f "${TARGET_HOME}/.mkshrc" ]; then
    append_block "${TARGET_HOME}/.mkshrc" "$POSIX_BODY"
fi

if has_shell tcsh || has_shell csh || [ -f "${TARGET_HOME}/.tcshrc" ] || [ -f "${TARGET_HOME}/.cshrc" ]; then
    append_block "${TARGET_HOME}/.cshrc" "$CSH_BODY"
    if [ -f "${TARGET_HOME}/.tcshrc" ]; then
        append_block "${TARGET_HOME}/.tcshrc" "$CSH_BODY"
    fi
fi

if has_shell fish || [ -d "${CONFIG_HOME}/fish" ]; then
    write_dropin "${CONFIG_HOME}/fish/conf.d/dti.fish" "$FISH_BODY"
fi

if has_shell pwsh || [ -d "${CONFIG_HOME}/powershell" ]; then
    append_block "${CONFIG_HOME}/powershell/profile.ps1" "$PWSH_BODY"
fi

if has_shell nu || [ -d "${CONFIG_HOME}/nushell" ]; then
    append_block "${CONFIG_HOME}/nushell/env.nu" "$NU_BODY"
fi

if has_shell elvish || [ -d "${CONFIG_HOME}/elvish" ]; then
    append_block "${CONFIG_HOME}/elvish/rc.elv" "$ELVISH_BODY"
fi

if has_shell xonsh || [ -d "${CONFIG_HOME}/xonsh" ] || [ -f "${TARGET_HOME}/.xonshrc" ]; then
    if [ -f "${TARGET_HOME}/.xonshrc" ]; then
        append_block "${TARGET_HOME}/.xonshrc" "$XONSH_BODY"
    else
        append_block "${CONFIG_HOME}/xonsh/rc.xsh" "$XONSH_BODY"
    fi
fi

printf 'Installed __INSTALL_SLUG__ to %s\n' "$INSTALL_DIR"
printf 'Command: %s/__COMMAND__\n' "$BIN_DIR"

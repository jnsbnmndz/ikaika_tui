#!/usr/bin/env bash
# Runs the full Linux setup, test, freeze, and installer verification inside an ubuntu:22.04 Docker container.
#
#     ./script.sh verify-linux [--platform linux/amd64|linux/arm64] [--no-build] [--keep-artifacts] [--start-docker]
#
# Mounts the repository read-only and copies it inside the container so the host macOS .venv is never touched.

set -euo pipefail

# shellcheck source=scripts/mac/lib/app-version.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib/app-version.sh"

PLATFORM="linux/amd64"
DO_BUILD=1
KEEP_ARTIFACTS=0
START_DOCKER=0
IMAGE="ubuntu:22.04"

while [ "$#" -gt 0 ]; do
    case "$1" in
        --platform)
            shift
            PLATFORM="${1:-linux/amd64}"
            ;;
        --no-build) DO_BUILD=0 ;;
        --keep-artifacts) KEEP_ARTIFACTS=1 ;;
        --start-docker) START_DOCKER=1 ;;
        --image)
            shift
            IMAGE="${1:-ubuntu:22.04}"
            ;;
        --help|-h|-Help)
            cat <<'EOF'

  verify-linux - verify the Linux pipeline inside a clean ubuntu:22.04 Docker container.

  Usage
    ./script.sh verify-linux [options]

  Runs setup-dev-env, check-all --build, build-installer --deb (debug and release),
  and per-user .tar.gz + .deb install/uninstall smoke tests without touching the Mac .venv.

  Options
    --platform <p>    Docker platform (default: linux/amd64; use linux/arm64 for faster native Apple Silicon runs)
    --image <img>     Base image (default: ubuntu:22.04)
    --no-build        run setup-dev-env + check-all only (skip PyInstaller freeze and packaging)
    --keep-artifacts  copy built Linux .tar.gz, .deb, and .sha256 files back into ./dist/
    --start-docker    launch Docker Desktop and wait for the daemon if it is not running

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

find_docker() {
    local candidate
    if command -v docker >/dev/null 2>&1; then
        command -v docker
        return 0
    fi
    for candidate in \
        /Applications/Docker.app/Contents/Resources/bin/docker \
        /usr/local/bin/docker \
        /opt/homebrew/bin/docker \
        "${HOME}/.docker/bin/docker" \
        "${HOME}/.orbstack/bin/docker"
    do
        if [ -x "$candidate" ]; then
            printf '%s' "$candidate"
            return 0
        fi
    done
    return 1
}

DOCKER_BIN="$(find_docker || true)"
if [ -z "$DOCKER_BIN" ]; then
    printf '  Docker CLI not found. Install Docker Desktop (or OrbStack) first.\n' >&2
    exit 1
fi

if ! "$DOCKER_BIN" info >/dev/null 2>&1; then
    if [ "$START_DOCKER" -eq 1 ] && [ -d "/Applications/Docker.app" ]; then
        printf '  Starting Docker Desktop...\n'
        open -a Docker
        waited=0
        while ! "$DOCKER_BIN" info >/dev/null 2>&1; do
            if [ "$waited" -ge 90 ]; then
                printf '  Timed out waiting for Docker daemon.\n' >&2
                exit 1
            fi
            sleep 2
            waited=$((waited + 2))
        done
    else
        printf '  Docker daemon is not running. Start Docker Desktop or pass --start-docker.\n' >&2
        exit 1
    fi
fi

ROOT="$(repo_root)"
DOCKER_ARGS=(
    run --rm
    --platform "$PLATFORM"
    -v "${ROOT}:/src:ro"
    -e "DO_BUILD=${DO_BUILD}"
    -e "KEEP_ARTIFACTS=${KEEP_ARTIFACTS}"
)
if [ "$KEEP_ARTIFACTS" -eq 1 ]; then
    mkdir -p "${ROOT}/dist"
    DOCKER_ARGS+=(-v "${ROOT}/dist:/out")
fi

printf '\n  verify-linux - %s (%s)\n\n' "$IMAGE" "$PLATFORM"

"$DOCKER_BIN" "${DOCKER_ARGS[@]}" "$IMAGE" bash -euo pipefail -c '
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends ca-certificates curl git binutils file dpkg >/dev/null

mkdir -p /work
tar -C /src --exclude=.venv --exclude=build --exclude=dist -cf - . | tar -C /work -xf -
cd /work

./script.sh setup-dev-env --no-hook

if [ "$DO_BUILD" -eq 1 ]; then
    ./script.sh check-all --build
    ./script.sh build-installer --deb
    ./script.sh build-installer --released --deb

    TEST_HOME="$(mktemp -d)"
    mkdir -p "${TEST_HOME}/.dti"
    printf "# kept\n" > "${TEST_HOME}/.dti/dti.toml"

    for archive in dist/*-linux-*.tar.gz; do
        extract_dir="$(mktemp -d)"
        tar -xzf "$archive" -C "$extract_dir"
        inner="$(find "$extract_dir" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
        HOME="$TEST_HOME" bash "${inner}/install.sh"
        rm -rf "$extract_dir"
    done

    HOME="$TEST_HOME" "${TEST_HOME}/.local/bin/dti" --version
    HOME="$TEST_HOME" "${TEST_HOME}/.local/bin/dti-debug" --version
    HOME="$TEST_HOME" bash "${TEST_HOME}/.local/share/dti-debug/uninstall.sh"
    HOME="$TEST_HOME" bash "${TEST_HOME}/.local/share/dti/uninstall.sh"
    test -f "${TEST_HOME}/.dti/dti.toml"

    for deb in dist/*.deb; do
        dpkg -i "$deb" >/dev/null
    done
    /usr/local/bin/dti --version
    /usr/local/bin/dti-debug --version
    dpkg -r dti dti-debug >/dev/null

    if [ "$KEEP_ARTIFACTS" -eq 1 ] && [ -d /out ]; then
        cp dist/*-linux-*.tar.gz dist/*-linux-*.tar.gz.sha256 dist/*.deb dist/*.deb.sha256 /out/
    fi
else
    ./script.sh check-all
fi
'

printf '\n  Linux Docker verification passed (%s, %s).\n\n' "$IMAGE" "$PLATFORM"

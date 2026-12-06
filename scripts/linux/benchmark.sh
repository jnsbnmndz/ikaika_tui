#!/usr/bin/env bash
# Times the frozen Linux app across bytecode levels in interleaved rounds.
#
#     ./script.sh benchmark [--levels 0,1,2] [--runs 9] [--no-build]
#
# Reports the minimum per command (the startup floor) and the repeat-run spread.

set -euo pipefail

# shellcheck source=scripts/linux/lib/app-version.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib/app-version.sh"

LEVELS="0"
RUNS=9
NO_BUILD=0

while [ "$#" -gt 0 ]; do
    case "$1" in
        --levels|-Levels)
            shift
            LEVELS="${1:-0}"
            ;;
        --runs|-Runs)
            shift
            RUNS="${1:-9}"
            ;;
        --no-build|-NoBuild) NO_BUILD=1 ;;
        --help|-h|-Help)
            cat <<'EOF'

  benchmark - time the frozen Linux app across build variants.

  Usage
    ./script.sh benchmark [--levels 0,1,2] [--runs 9] [--no-build]

  Times --version, list and doctor in interleaved rounds and prints the fastest
  run of each plus the spread between repeat runs.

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
ARCH="$(host_arch)"
PYTHON="$(resolve_python)"

IFS=',' read -r -a LEVEL_LIST <<< "$LEVELS"
BUILD_SPECS=()

for level in "${LEVEL_LIST[@]}"; do
    TARGET="${ROOT}/dist/dti-${VERSION}-linux-${ARCH}-O${level}"
    if [ "$NO_BUILD" -eq 0 ]; then
        printf '  building -O%s ...\n' "$level"
        bash "${ROOT}/scripts/linux/build-app.sh" --optimize "$level" --clean >/dev/null
        rm -rf "$TARGET"
        mv "${ROOT}/dist/dti-${VERSION}-linux-${ARCH}" "$TARGET"
    fi
    BIN="${TARGET}/dti"
    if [ ! -x "$BIN" ] && [ "$NO_BUILD" -eq 1 ] && [ "${#LEVEL_LIST[@]}" -eq 1 ]; then
        PLAIN="${ROOT}/dist/dti-${VERSION}-linux-${ARCH}/dti"
        if [ -x "$PLAIN" ]; then BIN="$PLAIN"; fi
    fi
    if [ -x "$BIN" ]; then
        BUILD_SPECS+=("-O${level}=${BIN}")
    fi
done

if [ "${#BUILD_SPECS[@]}" -eq 0 ]; then
    printf '  nothing to measure\n' >&2
    exit 1
fi

"$PYTHON" - "$VERSION" "$ARCH" "$RUNS" "${BUILD_SPECS[@]}" <<'PY'
import os
import pathlib
import platform
import subprocess
import sys
import time

version, arch, runs_raw, *specs = sys.argv[1:]
runs = int(runs_raw)
commands = ("--version", "list", "doctor")
builds = [tuple(spec.split("=", 1)) for spec in specs]

for _, binary in builds:
    for cmd in commands:
        subprocess.run([binary, cmd], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)

samples = {(name, cmd): [] for name, _ in builds for cmd in commands}
for _ in range(runs):
    for name, binary in builds:
        for cmd in commands:
            start = time.perf_counter_ns()
            subprocess.run([binary, cmd], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            samples[(name, cmd)].append((time.perf_counter_ns() - start) / 1_000_000)

where = "a GitHub runner" if os.environ.get("GITHUB_ACTIONS") else "a Linux host"
runtime = f"CPython {platform.python_version()}, Linux {arch}, {where}"
print(f"\n  benchmark - dti {version} on {runtime}")
print(f"  fastest of {runs} interleaved rounds, milliseconds\n")

header = "| Build | Size MB | " + " | ".join(commands) + " |"
sep = "|---|---|" + "|".join("---" for _ in commands) + "|"
lines = [header, sep]
spread = 0.0
for name, binary in builds:
    tree = pathlib.Path(binary).parent
    size_mb = sum(p.stat().st_size for p in tree.rglob("*") if p.is_file()) / (1024 * 1024)
    cells = []
    for cmd in commands:
        ordered = sorted(samples[(name, cmd)])
        cells.append(str(round(ordered[0])))
        spread = max(spread, ordered[-1] - ordered[0])
    lines.append(f"| `{name}` | {size_mb:.1f} | " + " | ".join(cells) + " |")

for line in lines:
    print("  " + line)
print(f"\n  spread across repeat runs: {round(spread)} ms\n")

summary = os.environ.get("GITHUB_STEP_SUMMARY")
if summary:
    with open(summary, "a", encoding="utf-8") as handle:
        handle.write(f"## Startup benchmark - {version} on {runtime}\n\n")
        handle.write(f"Fastest of {runs} interleaved rounds, milliseconds.\n\n")
        handle.write("\n".join(lines) + "\n")
PY

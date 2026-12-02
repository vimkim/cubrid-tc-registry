#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ARCHIFY="${ARCHIFY:-$HOME/.agents/skills/archify}"

if [ ! -f "$ARCHIFY/bin/archify.mjs" ]; then
    echo "error: archify not found at $ARCHIFY (override with ARCHIFY=...)" >&2
    exit 1
fi

if [ -z "${ARCHIFY_CHROME:-}" ]; then
    for cand in "$HOME"/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell; do
        if [ -x "$cand" ]; then
            export ARCHIFY_CHROME="$cand"
            break
        fi
    done
fi

tmp_dir="$(mktemp -d)"
cleanup() {
    rm -rf "${tmp_dir:?}" "${repo_root:?}/.archify"
}
trap cleanup EXIT

cd "$repo_root"

build_pair() {
    local dtype="$1"
    local src="$2"
    local name="$3"
    local out_dir="$4"
    local html="$tmp_dir/${name}.html"

    node "$ARCHIFY/bin/archify.mjs" finalize "$dtype" "$src" "$html" \
        --repo-root "$repo_root" --quality showcase --json >/dev/null

    rm -f "${out_dir}/${name}-light.svg" "${out_dir}/${name}-dark.svg"
    node "$ARCHIFY/bin/export-svg.mjs" "$html" "${out_dir}/${name}-light.svg" light
    node "$ARCHIFY/bin/export-svg.mjs" "$html" "${out_dir}/${name}-dark.svg" dark
}

build_pair architecture "assets/readme/source/how-it-works.json" "how-it-works" "assets/readme"
build_pair workflow "assets/architecture/source/verdict-and-readiness.json" "verdict-and-readiness" "assets/architecture"

#!/usr/bin/env bash
# Refreshes the editor's model custom preview: the nightstand-screen firmware's UI built for the browser
# (rgregg/nightstand-screen tools/web), copied into the add-on's frontend/nightstand/.
#
#   scripts/update_nightstand_preview.sh [<ref>]      # default: main of the GitHub repository
#   NIGHTSTAND_REPO=~/src/nightstand-screen scripts/update_nightstand_preview.sh <ref>
#
# Builds from a fresh clone at exactly <ref> (Docker with the pinned Emscripten image, see tools/web/build.sh
# there), so the result does not depend on any local checkout's state; build-info.json records the commit.
set -euo pipefail

REPO="${NIGHTSTAND_REPO:-https://github.com/rgregg/nightstand-screen.git}"
REF="${1:-main}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="$HERE/nspanel-lovelace-ui/rootfs/usr/bin/mqtt-manager/frontend/nightstand"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
git clone -q --no-checkout "$REPO" "$WORK/src"
git -C "$WORK/src" checkout -q --detach "$REF"
"$WORK/src/tools/web/build.sh" >/dev/null

if grep -q '"dirty": true' "$WORK/src/tools/web/dist/build-info.json"; then
  echo "the build is not from a clean tree" >&2
  exit 1
fi
rm -rf "$TARGET.new"
cp -r "$WORK/src/tools/web/dist" "$TARGET.new"
cp "$TARGET/README.md" "$TARGET.new/README.md" 2>/dev/null || true
rm -rf "$TARGET"
mv "$TARGET.new" "$TARGET"
echo "frontend/nightstand now holds nightstand-screen $(git -C "$WORK/src" rev-parse --short HEAD):"
cat "$TARGET/build-info.json"

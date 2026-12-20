#!/bin/sh
# Build only the preferences controls. No host helper or system changes required.
set -eu
cd "$(dirname "$0")/.."
build=$(mktemp -d)
trap 'rm -rf "$build"' EXIT
echo '#define SANDBOXED_LIBFLATPAK 1' > "$build/config.h"
${CC:-cc} -Wall -I"$build" -Isrc src/bz-update-sharing.c tests/test-update-sharing.c \
  $(pkg-config --cflags --libs libadwaita-1 gtk4) -o "$build/test-sharing"
if command -v xvfb-run >/dev/null; then
  xvfb-run -a "$build/test-sharing"
else
  "$build/test-sharing"
fi

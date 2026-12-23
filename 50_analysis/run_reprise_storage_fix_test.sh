#!/bin/bash
# Checks the proposed RepriseOS fix (reprise_storage_fix.patch) without touching
# 40_src: copies payload/rvx/storage.c and its test fixture to a temp dir, applies
# the patch, builds and runs RepriseOS's own fixture (with the added Hitachi
# cases) and reprise_storage_check.c on both real IDENTIFY dumps, before and
# after the patch.  Output: 50_analysis/out/reprise_storage_fix_test.txt
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
SRC=$ROOT/40_src/repriseos
W=$(mktemp -d)
trap 'rm -rf "$W"' EXIT
mkdir -p "$W/payload/rvx" "$W/patching/tests/fixtures"
cp "$SRC/payload/rvx/storage.c" "$W/payload/rvx/"
cp "$SRC/patching/tests/fixtures/storage.c" "$W/patching/tests/fixtures/"
IDS=("$ROOT/10_hitachi/ata/identify_info.bin" "$ROOT/20_iflash/ata/identify_info.bin")
{
  echo "repriseos commit: $(git -C "$SRC" rev-parse HEAD)"
  echo "== before patch (unmodified storage.c)"
  cc -O0 -o "$W/check0" "$ROOT/50_analysis/reprise_storage_check.c" "$W/payload/rvx/storage.c"
  (cd "$ROOT" && "$W/check0" "${IDS[@]/#$ROOT\//}")
  (cd "$W" && patch -s -p1 < "$ROOT/50_analysis/reprise_storage_fix.patch")
  echo "== after patch"
  cc -O0 -o "$W/fixture" "$W/patching/tests/fixtures/storage.c"
  "$W/fixture" && echo "RepriseOS fixture patching/tests/fixtures/storage.c (with Hitachi cases): all asserts passed"
  cc -O0 -o "$W/check1" "$ROOT/50_analysis/reprise_storage_check.c" "$W/payload/rvx/storage.c"
  (cd "$ROOT" && "$W/check1" "${IDS[@]/#$ROOT\//}")
} 2>&1 | tee "$ROOT/50_analysis/out/reprise_storage_fix_test.txt"

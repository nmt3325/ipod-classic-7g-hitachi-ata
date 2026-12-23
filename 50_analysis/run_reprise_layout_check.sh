#!/usr/bin/env bash
# Run RepriseOS usb-helper's disk-layout validation (layout.c, unmodified) on
#   1. the emulation images built by 60_emulation/build_images.sh
#      (reconstructed Hitachi MBR / iFlash MBR + iFlash 192 MiB firmware
#       partition + mkfs.fat FAT32 with 4096-byte sectors), and
#   2. a sparse scratch image of the OLD (pre-rebuild) Hitachi layout made from
#      10_hitachi/disk/first-block.img + firmware-64MiB.img + data-first-1MiB.img.
# The real device's current data-partition boot sector (after the MBR rebuild
# and re-format) was not captured, so case 1 is only an approximation (T4).
# Everything is read-only except the scratch image under $TMPDIR.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/50_analysis/out/reprise_layout_check.txt"
BIN="${TMPDIR:-/tmp}/reprise_layout_check"
SCRATCH="${TMPDIR:-/tmp}/hitachi-old-layout.img"
REPRISE_REV="$(git -C "$ROOT/40_src/repriseos" rev-parse HEAD)"

cc -O0 -Wall -I"$ROOT/40_src/repriseos/usb-helper" -o "$BIN" \
   "$ROOT/50_analysis/reprise_layout_check.c" "$ROOT/40_src/repriseos/usb-helper/layout.c"

run() {  # name image total
  echo "## $1"
  echo "image: $2 (total $3 x 512-byte sectors)"
  set +e
  "$BIN" "$2" "$3"
  echo "exit=$?"
  set -e
  echo
}

{
  echo "# RepriseOS usb-helper layout check (file_layout_ok from usb-helper/layout.c)"
  echo "repriseos commit: $REPRISE_REV"
  echo "layout.c sha256: $(sha256sum "$ROOT/40_src/repriseos/usb-helper/layout.c" | cut -d' ' -f1)"
  echo "date: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  for n in iflash-layout:3897344 hitachi-layout:78140160; do
    img="$ROOT/60_emulation/images/${n%%:*}.img"
    if [ -f "$img" ]; then run "emulation image ${n%%:*}" "$img" "${n##*:}";
    else echo "## ${n%%:*}: image not present (run 60_emulation/build_images.sh)"; echo; fi
  done
  rm -f "$SCRATCH"
  truncate -s $((78140160 * 512)) "$SCRATCH"
  dd if="$ROOT/10_hitachi/disk/first-block.img" of="$SCRATCH" bs=4096 count=1 conv=notrunc status=none
  dd if="$ROOT/10_hitachi/disk/firmware-64MiB.img" of="$SCRATCH" bs=4096 seek=63 conv=notrunc status=none
  dd if="$ROOT/10_hitachi/disk/data-first-1MiB.img" of="$SCRATCH" bs=4096 seek=16510 conv=notrunc status=none
  run "old Hitachi layout (pre-rebuild MBR + old 64 MiB firmware partition + old FAT32 boot sector at 4K block 16510)" "$SCRATCH" 78140160
  rm -f "$SCRATCH"
} | tee "$OUT"

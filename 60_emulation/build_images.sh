#!/bin/bash
# Build the sparse emulator disk images used by run_matrix.sh.
#   images/iflash-layout.img   : 3,897,344 x 512 B  (iFlash capacity, iFlash MBR)
#   images/hitachi-layout.img  : 78,140,160 x 512 B (Hitachi capacity, reconstructed MBR)
# Both: block 0 = real MBR block (4096 B), firmware partition = the real
# 192 MiB iFlash firmware partition at 4K-block 63, FAT32 (4096-byte sectors)
# data partition at 4K-block 49278 containing the user's /.rockbox (Rockbox 4.0).
# Nothing here touches the iPod; inputs are the read-only copies in 10_/20_/01_.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT=$ROOT/60_emulation/images
SRC=$ROOT/01_original/iPod-Hitach/hitachi-before-firmware-reconstruction-20261222-015203/data-files/.rockbox
FW=$ROOT/20_iflash/disk/firmware-192MiB.img
mkdir -p "$OUT"
STAGE=$OUT/stage
rm -rf "$STAGE"; mkdir -p "$STAGE"
# copy .rockbox without macOS AppleDouble/.DS_Store files
(cd "$(dirname "$SRC")" && find .rockbox -name '._*' -prune -o -name '.DS_Store' -prune -o -print | cpio -pdm --quiet "$STAGE")
chmod -R u+w "$STAGE"

# rockbox.bin = rockbox.ipod without its 8-byte header (checksum + "ip6g")
head -c 8 "$SRC/rockbox.ipod" | xxd > "$OUT/rockbox.ipod.header.txt"
tail -c +9 "$SRC/rockbox.ipod" > "$OUT/rockbox.bin"

mbr_field() { # $1=mbr file $2=slot(1..4) $3=start|size
  /usr/bin/python3 - "$@" <<'EOF'
import struct, sys
b = open(sys.argv[1], 'rb').read(512)
off = 0x1be + 16 * (int(sys.argv[2]) - 1)
s, n = struct.unpack('<II', b[off + 8:off + 16])
print(s if sys.argv[3] == 'start' else n)
EOF
}

mk() { # name sectors512 mbrfile sec_per_clus
  local name=$1 sectors=$2 mbr=$3 spc=$4
  local img=$OUT/$name.img
  rm -f "$img"
  truncate -s $((sectors * 512)) "$img"
  dd if="$mbr" of="$img" bs=4096 count=1 conv=notrunc status=none
  dd if="$FW" of="$img" bs=4096 seek=63 conv=notrunc status=none
  local start size
  start=$(mbr_field "$mbr" 1 start); size=$(mbr_field "$mbr" 1 size)
  mkfs.fat -F 32 -S 4096 -s "$spc" -R 32 -f 2 -h "$start" -n ROCKBOX -i 1c0ffee1 --invariant \
      --offset="$start" "$img" $((size * 4)) > "$OUT/$name.mkfs.log" 2>&1
  (cd "$STAGE" && MTOOLS_SKIP_CHECK=1 mcopy -s -i "$img@@$((start * 4096))" .rockbox ::/)
  MTOOLS_SKIP_CHECK=1 mdir -i "$img@@$((start * 4096))" ::/.rockbox > "$OUT/$name.mdir.txt"
  echo "$name: $(stat -c %s "$img") bytes, data partition start $start size $size (4K blocks), spc $spc"
}

mk iflash-layout 3897344 "$ROOT/20_iflash/disk/first-block.img" 1
mk hitachi-layout 78140160 "$ROOT/10_hitachi/disk/reconstructed-first-block.img" 8
cd "$OUT" && sha256sum rockbox.bin > SHA256SUMS && \
  for f in iflash-layout.img hitachi-layout.img; do
    # hash of the allocated (non-hole) layout = first 256 MiB + FAT region is enough to identify it
    echo "$(head -c 268435456 "$f" | sha256sum | cut -d' ' -f1)  $f(first 256MiB)" >> SHA256SUMS
  done
cat "$OUT/SHA256SUMS"

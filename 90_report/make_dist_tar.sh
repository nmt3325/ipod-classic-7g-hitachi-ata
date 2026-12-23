#!/bin/bash
# Build the distributable tarball dist/ipod7g-hitachi-investigation-report-20261222.tar.gz
# (contents: README.md section 2).  It deliberately leaves out every file that
# contains Apple firmware (firmware-*.img, data-first-1MiB.img, the emulator disk
# images built from them, 30_reference/ipsw/ and 60_emulation/forks/inputs/), the
# originals (01_original/), third-party clones (40_src/, 60_emulation/qemu-src/,
# 60_emulation/forks/smspiegel-src/), build output (60_emulation/qemu-build/,
# 60_emulation/forks/smspiegel-build/) and __pycache__/.
# Run 90_report/make_manifest.sh first.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
NAME=ipod7g-hitachi-investigation-report-20261222
cd "$ROOT"
mkdir -p dist
LIST=$(mktemp)
trap 'rm -f "$LIST"' EXIT
{
  printf '%s\n' REPORT.md README.md MANIFEST.sha256
  find 90_report 50_analysis 10_hitachi/ata 20_iflash/ata -type f -not -path '*/__pycache__/*'
  find 30_reference -type f -not -path '30_reference/ipsw/*'
  printf '%s\n' 10_hitachi/disk/first-block.img 10_hitachi/disk/reconstructed-first-block.img \
                20_iflash/disk/first-block.img
  find 00_transfer -maxdepth 1 -type f \( -name '*.txt' -o -name '*.log' -o -name '*.sha256' \)
  find 60_emulation -maxdepth 1 -type f
  find 60_emulation/patches 60_emulation/runs -type f
  find 60_emulation/images -maxdepth 1 -type f ! -name '*.img'
  find 60_emulation/forks -type f \
       -not -path '60_emulation/forks/smspiegel-src/*' -not -path '60_emulation/forks/smspiegel-build/*' \
       -not -path '60_emulation/forks/inputs/*' -not -path '*/__pycache__/*'
} | LC_ALL=C sort > "$LIST"
# safety net: nothing that carries Apple firmware or a big image may slip in
if grep -E '(firmware-[0-9]+MiB\.img|data-first-1MiB\.img|-layout\.img|\.tar$|^01_original/|^40_src/|qemu-src/|qemu-build/|^30_reference/ipsw/|\.ipsw$|Firmware-3[0-9]\.|smspiegel-(src|build)/|^60_emulation/forks/inputs/|__pycache__|\.img1$|osos.*\.(bin|body|img)$|reprise-body\.bin$)' "$LIST"; then
  echo "refusing: excluded file in list" >&2; exit 1
fi
while IFS= read -r f; do
  if [ "$(stat -c %s "$f")" -gt 2000000 ]; then echo "refusing: $f is larger than 2 MB" >&2; exit 1; fi
done < "$LIST"
tar --owner=0 --group=0 --numeric-owner --no-recursion \
    --transform "s|^|$NAME/|" -czf "dist/$NAME.tar.gz" -T "$LIST"
( cd dist && sha256sum "$NAME.tar.gz" > "$NAME.tar.gz.sha256" )
echo "$(wc -l < "$LIST") files -> dist/$NAME.tar.gz ($(stat -c %s "dist/$NAME.tar.gz") bytes)"
cat "dist/$NAME.tar.gz.sha256"

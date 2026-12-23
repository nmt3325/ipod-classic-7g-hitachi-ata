#!/bin/bash
# Regenerate $ROOT/MANIFEST.sha256 (scope: README.md section 7).
# Run 90_report/build_report.py first if any report part changed.
# Not hashed here: README.md, MANIFEST.sha256, 01_original/ (see
# 00_transfer/korakuen-received-sha256.txt), 40_src/, 60_emulation/qemu-src/,
# 60_emulation/qemu-build/, 60_emulation/images/*.img (see images/SHA256SUMS),
# 60_emulation/images/stage/, 60_emulation/forks/smspiegel-src/ (git clone),
# 60_emulation/forks/smspiegel-build/ (build output), 60_emulation/forks/inputs/
# (decrypted Apple firmware, created only by the user, see forks/INPUTS.md),
# __pycache__/, dist/.
# 30_reference/ipsw/ (Apple IPSWs and the files unzipped from them) IS hashed here,
# but is not put into the distributable tarball.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
{
  echo REPORT.md
  find 00_transfer 10_hitachi 20_iflash 30_reference 50_analysis 90_report -type f -not -path '*/__pycache__/*'
  find 60_emulation -maxdepth 1 -type f
  find 60_emulation/patches 60_emulation/runs -type f
  find 60_emulation/images -maxdepth 1 -type f ! -name '*.img'
  find 60_emulation/forks -type f \
       -not -path '60_emulation/forks/smspiegel-src/*' -not -path '60_emulation/forks/smspiegel-build/*' \
       -not -path '60_emulation/forks/inputs/*' -not -path '*/__pycache__/*'
} | LC_ALL=C sort | xargs -d '\n' sha256sum -- > MANIFEST.sha256.tmp
mv MANIFEST.sha256.tmp MANIFEST.sha256
echo "MANIFEST.sha256: $(wc -l < MANIFEST.sha256) files"

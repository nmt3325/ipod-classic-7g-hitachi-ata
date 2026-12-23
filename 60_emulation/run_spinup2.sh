#!/bin/bash
# Spin-up model 2 cases (added 2026-12-22): the drive answers IDENTIFY/SET
# FEATURES at once, but media reads/writes before IPOD_ATA_MEDIA_READY_MS are
# held with BSY (first media access waits for the spindle).  The ready times
# are ASSUMPTIONS chosen around two reference points:
#   ~900 ms : Rockbox commit 7c05f36b9 (2026-11-26) reports a 160GB thin
#             ipod6g whose first post-reset transfer takes ~0.9 s to begin
#   1318 ms : the Hitachi's own SMART attribute 3 (average spin-up time)
# Rockbox 4.0 waits 0.5 s for the start of a DMA transfer, then SRST + retry.
set -uo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
EMU=$ROOT/60_emulation
IMG_HI=$EMU/images/hitachi-layout.img
ID_HI=$ROOT/10_hitachi/ata/identify_info.bin
R="bash $EMU/run_case.sh"
B="IPOD_IDENTIFY=$ID_HI|IPOD_ATA_STRICT=1"
cases=(
 "D1r2_C1+strict_qemu-with-model2|$IMG_HI|$B"
 "I1_D1+mediaready900ms|$IMG_HI|$B|IPOD_ATA_MEDIA_READY_MS=900"
 "I2_D1+mediaready1318ms|$IMG_HI|$B|IPOD_ATA_MEDIA_READY_MS=1318"
 "I3_D1+mediaready2000ms|$IMG_HI|$B|IPOD_ATA_MEDIA_READY_MS=2000"
 "I4_D1+mediaready3000ms|$IMG_HI|$B|IPOD_ATA_MEDIA_READY_MS=3000"
)
for c in "${cases[@]}"; do
  IFS='|' read -r name img _ <<< "$c"
  IFS='|' read -r -a ev <<< "${c#*|*|}"
  $R "$name" "$img" "${ev[@]}" > /dev/null 2>&1 &
  sleep 0.3
done
wait
for c in "${cases[@]}"; do n=${c%%|*}; echo "== $n"; tail -3 "$EMU/runs/$n/summary.txt"; done | tee "$EMU/runs/spinup2-summary.txt"

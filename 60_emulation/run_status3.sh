#!/bin/bash
# Spin-up model 3 cases (added 2026-12-22): during the model-1 BSY period the
# status register reads IPOD_ATA_BUSY_STATUS instead of 0x80 (BSY only).
#   0xff : a bus the drive does not drive yet (every bit 1: BSY, DRDY, ERR ...)
#   0x81 : BSY with ERR
# Background: RepriseOS payload/rvx/disk.c states that Apple's osos 2.0.5
# ATA_WaitNotBusy tests ERR before BSY, so such a status fails ATA_Open at once,
# and that flash adapters' bridges can read 0xff after power-up.  Rockbox 4.0's
# ata_wait_for_not_bsy() tests BSY only.  Whether the real Hitachi ever reads
# 0xff / BSY+ERR is NOT known (ASSUMPTION).  Compare with E2 (3 s), E4 (9.5 s)
# and E5 (12 s), which use the same BSY times with status 0x80.
set -uo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
EMU=$ROOT/60_emulation
IMG_HI=$EMU/images/hitachi-layout.img
ID_HI=$ROOT/10_hitachi/ata/identify_info.bin
R="bash $EMU/run_case.sh"
B="IPOD_IDENTIFY=$ID_HI|IPOD_ATA_STRICT=1"
cases=(
 "D1r3_C1+strict_qemu-with-model3|$IMG_HI|$B"
 "J1_D1+busy3000ms-status0xff|$IMG_HI|$B|IPOD_ATA_BUSY_MS=3000|IPOD_ATA_BUSY_STATUS=0xff"
 "J2_D1+busy9500ms-status0xff|$IMG_HI|$B|IPOD_ATA_BUSY_MS=9500|IPOD_ATA_BUSY_STATUS=0xff"
 "J3_D1+busy12000ms-status0xff|$IMG_HI|$B|IPOD_ATA_BUSY_MS=12000|IPOD_ATA_BUSY_STATUS=0xff"
 "J4_D1+busy3000ms-status0x81|$IMG_HI|$B|IPOD_ATA_BUSY_MS=3000|IPOD_ATA_BUSY_STATUS=0x81"
)
for c in "${cases[@]}"; do
  IFS='|' read -r name img _ <<< "$c"
  IFS='|' read -r -a ev <<< "${c#*|*|}"
  $R "$name" "$img" "${ev[@]}" > /dev/null 2>&1 &
  sleep 0.3
done
wait
for c in "${cases[@]}"; do n=${c%%|*}; echo "== $n"; tail -3 "$EMU/runs/$n/summary.txt"; done | tee "$EMU/runs/status3-summary.txt"

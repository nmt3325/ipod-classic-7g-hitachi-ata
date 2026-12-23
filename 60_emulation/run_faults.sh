#!/bin/bash
# Fault-injection cases (added 2026-12-22): does Rockbox 4.0 hide transient
# media errors?  The faults are an ASSUMPTION (no measurement says the real
# Hitachi/cable produces them); the point is to show how Rockbox's retry/SRST
# logic behaves, which Apple's driver may not share.
set -uo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
EMU=$ROOT/60_emulation
IMG_HI=$EMU/images/hitachi-layout.img
ID_HI=$ROOT/10_hitachi/ata/identify_info.bin
R="bash $EMU/run_case.sh"
B="IPOD_IDENTIFY=$ID_HI|IPOD_ATA_STRICT=1"
cases=(
 "D1r_C1+strict_rebuilt-qemu|$IMG_HI|$B"
 "H1_D1+fault-every25|$IMG_HI|$B|IPOD_ATA_FAIL_RW_EVERY=25"
 "H2_D1+fault-every2|$IMG_HI|$B|IPOD_ATA_FAIL_RW_EVERY=2"
 "H3_D1+fault-all|$IMG_HI|$B|IPOD_ATA_FAIL_RW_EVERY=1"
 "H4_D1+fault-first8|$IMG_HI|$B|IPOD_ATA_FAIL_RW_FIRST=8"
)
for c in "${cases[@]}"; do
  IFS='|' read -r name img _ <<< "$c"
  IFS='|' read -r -a ev <<< "${c#*|*|}"
  $R "$name" "$img" "${ev[@]}" > /dev/null 2>&1 &
  sleep 0.3
done
wait
for c in "${cases[@]}"; do n=${c%%|*}; echo "== $n"; tail -3 "$EMU/runs/$n/summary.txt"; done | tee "$EMU/runs/faults-summary.txt"

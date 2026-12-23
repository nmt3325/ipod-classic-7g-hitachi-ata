#!/bin/bash
# Emulation matrix: iFlash-like baseline, then change ONE Hitachi condition at a time.
# OS under test = user's Rockbox 4.0 (Apple firmware cannot be run: no decrypted ONB/osos).
# Runs in parallel (independent QEMU instances, -snapshot), ~40 s wall in total.
set -uo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
EMU=$ROOT/60_emulation
IMG_IF=$EMU/images/iflash-layout.img
IMG_HI=$EMU/images/hitachi-layout.img
ID_IF=$ROOT/20_iflash/ata/identify_info.bin
ID_HI=$ROOT/10_hitachi/ata/identify_info.bin
SM_HI=$ROOT/10_hitachi/ata/smart_data.bin
SM_IF=$ROOT/20_iflash/ata/smart_data.bin
R="bash $EMU/run_case.sh"
sed -i 's|^pkill .*$|true|' "$EMU/run_case.sh"   # parallel-safe
cases=(
 "00_qemu-default-identify|$IMG_IF"
 "A1_iflash-id_iflash-img|$IMG_IF|IPOD_IDENTIFY=$ID_IF|IPOD_SMART=$SM_IF"
 "A2_iflash-id_iflash-img_strict|$IMG_IF|IPOD_IDENTIFY=$ID_IF|IPOD_SMART=$SM_IF|IPOD_ATA_STRICT=1"
 "A3_iflash-id_hitachi-img|$IMG_HI|IPOD_IDENTIFY=$ID_IF|IPOD_SMART=$SM_IF"
 "B1_hitachi-id_iflash-img|$IMG_IF|IPOD_IDENTIFY=$ID_HI"
 "C1_hitachi-id_hitachi-img|$IMG_HI|IPOD_IDENTIFY=$ID_HI"
 "D1_C1+strict|$IMG_HI|IPOD_IDENTIFY=$ID_HI|IPOD_ATA_STRICT=1"
 "E1_D1+busy1300ms|$IMG_HI|IPOD_IDENTIFY=$ID_HI|IPOD_ATA_STRICT=1|IPOD_ATA_BUSY_MS=1300"
 "E2_D1+busy3000ms|$IMG_HI|IPOD_IDENTIFY=$ID_HI|IPOD_ATA_STRICT=1|IPOD_ATA_BUSY_MS=3000"
 "E3_D1+busy6000ms|$IMG_HI|IPOD_IDENTIFY=$ID_HI|IPOD_ATA_STRICT=1|IPOD_ATA_BUSY_MS=6000"
 "E4_D1+busy9500ms|$IMG_HI|IPOD_IDENTIFY=$ID_HI|IPOD_ATA_STRICT=1|IPOD_ATA_BUSY_MS=9500"
 "E5_D1+busy12000ms|$IMG_HI|IPOD_IDENTIFY=$ID_HI|IPOD_ATA_STRICT=1|IPOD_ATA_BUSY_MS=12000"
 "F1_D1+nolba48|$IMG_HI|IPOD_IDENTIFY=$ID_HI|IPOD_ATA_STRICT=1|IPOD_ATA_NO_LBA48=1"
 "G1_D1+smart|$IMG_HI|IPOD_IDENTIFY=$ID_HI|IPOD_ATA_STRICT=1|IPOD_SMART=$SM_HI"
)
for c in "${cases[@]}"; do
  IFS='|' read -r name img envs <<< "$c"
  IFS='|' read -r -a ev <<< "${c#*|*|}"
  [ "$envs" = "" ] && ev=()
  $R "$name" "$img" "${ev[@]}" > /dev/null 2>&1 &
  sleep 0.3
done
wait
for c in "${cases[@]}"; do n=${c%%|*}; echo "== $n"; cat "$EMU/runs/$n/summary.txt" | tail -2; done

#!/bin/bash
# The 29 HDD-emulation cases of ../run_matrix.sh, ../run_faults.sh, ../run_spinup2.sh
# and ../run_status3.sh, ported UNCHANGED to the forked emulator, plus K-cases for
# the ATA interrupt model (IPOD_ATA_IRQ_BITS / _DEVIRQ_NONDATA / _DEVIRQ_DELAY_MS).
#   [OS=rockbox|stock204|stock205|reprise204|reprise205] [ONLY=<regex>] [JOBS=10] \
#       forks/run_matrix_fork.sh
# Independent QEMU instances (-snapshot) run in parallel batches of $JOBS.
# For an OS whose inputs are missing every case is recorded as SKIPPED.
# IMG_IF / IMG_HI override the two disk images.  Both default images carry the
# user's own firmware partition (= IPSW 2.0.4); for stock205 / reprise205 pass
# copies whose firmware partition was rebuilt from Firmware-38.9.0.5 (forks/INPUTS.md).
set -uo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
EMU=$ROOT/60_emulation
F=$EMU/forks
OS=${OS:-rockbox}; export OS
JOBS=${JOBS:-10}
ONLY=${ONLY:-.}
IMG_IF=${IMG_IF:-$EMU/images/iflash-layout.img}
IMG_HI=${IMG_HI:-$EMU/images/hitachi-layout.img}
ID_IF=$ROOT/20_iflash/ata/identify_info.bin
ID_HI=$ROOT/10_hitachi/ata/identify_info.bin
SM_HI=$ROOT/10_hitachi/ata/smart_data.bin
SM_IF=$ROOT/20_iflash/ata/smart_data.bin
R="bash $F/run_case_fork.sh"
B="IPOD_IDENTIFY=$ID_HI|IPOD_ATA_STRICT=1"
cases=(
 # --- run_matrix.sh (14) ---
 "00_qemu-default-identify|$IMG_IF"
 "A1_iflash-id_iflash-img|$IMG_IF|IPOD_IDENTIFY=$ID_IF|IPOD_SMART=$SM_IF"
 "A2_iflash-id_iflash-img_strict|$IMG_IF|IPOD_IDENTIFY=$ID_IF|IPOD_SMART=$SM_IF|IPOD_ATA_STRICT=1"
 "A3_iflash-id_hitachi-img|$IMG_HI|IPOD_IDENTIFY=$ID_IF|IPOD_SMART=$SM_IF"
 "B1_hitachi-id_iflash-img|$IMG_IF|IPOD_IDENTIFY=$ID_HI"
 "C1_hitachi-id_hitachi-img|$IMG_HI|IPOD_IDENTIFY=$ID_HI"
 "D1_C1+strict|$IMG_HI|$B"
 "E1_D1+busy1300ms|$IMG_HI|$B|IPOD_ATA_BUSY_MS=1300"
 "E2_D1+busy3000ms|$IMG_HI|$B|IPOD_ATA_BUSY_MS=3000"
 "E3_D1+busy6000ms|$IMG_HI|$B|IPOD_ATA_BUSY_MS=6000"
 "E4_D1+busy9500ms|$IMG_HI|$B|IPOD_ATA_BUSY_MS=9500"
 "E5_D1+busy12000ms|$IMG_HI|$B|IPOD_ATA_BUSY_MS=12000"
 "F1_D1+nolba48|$IMG_HI|$B|IPOD_ATA_NO_LBA48=1"
 "G1_D1+smart|$IMG_HI|$B|IPOD_SMART=$SM_HI"
 # --- run_faults.sh (5) ---
 "D1r_C1+strict_rebuilt-qemu|$IMG_HI|$B"
 "H1_D1+fault-every25|$IMG_HI|$B|IPOD_ATA_FAIL_RW_EVERY=25"
 "H2_D1+fault-every2|$IMG_HI|$B|IPOD_ATA_FAIL_RW_EVERY=2"
 "H3_D1+fault-all|$IMG_HI|$B|IPOD_ATA_FAIL_RW_EVERY=1"
 "H4_D1+fault-first8|$IMG_HI|$B|IPOD_ATA_FAIL_RW_FIRST=8"
 # --- run_spinup2.sh (5) ---
 "D1r2_C1+strict_qemu-with-model2|$IMG_HI|$B"
 "I1_D1+mediaready900ms|$IMG_HI|$B|IPOD_ATA_MEDIA_READY_MS=900"
 "I2_D1+mediaready1318ms|$IMG_HI|$B|IPOD_ATA_MEDIA_READY_MS=1318"
 "I3_D1+mediaready2000ms|$IMG_HI|$B|IPOD_ATA_MEDIA_READY_MS=2000"
 "I4_D1+mediaready3000ms|$IMG_HI|$B|IPOD_ATA_MEDIA_READY_MS=3000"
 # --- run_status3.sh (5) ---
 "D1r3_C1+strict_qemu-with-model3|$IMG_HI|$B"
 "J1_D1+busy3000ms-status0xff|$IMG_HI|$B|IPOD_ATA_BUSY_MS=3000|IPOD_ATA_BUSY_STATUS=0xff"
 "J2_D1+busy9500ms-status0xff|$IMG_HI|$B|IPOD_ATA_BUSY_MS=9500|IPOD_ATA_BUSY_STATUS=0xff"
 "J3_D1+busy12000ms-status0xff|$IMG_HI|$B|IPOD_ATA_BUSY_MS=12000|IPOD_ATA_BUSY_STATUS=0xff"
 "J4_D1+busy3000ms-status0x81|$IMG_HI|$B|IPOD_ATA_BUSY_MS=3000|IPOD_ATA_BUSY_STATUS=0x81"
 # --- NEW: ATA interrupt model (ASSUMPTIONS, see patches/add_irq_model.py) ---
 "K1_D1+irq-prefork-bit0only|$IMG_HI|$B|IPOD_ATA_IRQ_BITS=0x01"
 "K2_D1+irq-bit2only-no-xferdone|$IMG_HI|$B|IPOD_ATA_IRQ_BITS=0x04"
 "K3_D1+irq-none|$IMG_HI|$B|IPOD_ATA_IRQ_BITS=0x00"
 "K4_D1+no-devirq-after-nondata|$IMG_HI|$B|IPOD_ATA_DEVIRQ_NONDATA=0"
 "K5_D1+devirq-late8000ms|$IMG_HI|$B|IPOD_ATA_DEVIRQ_DELAY_MS=8000"
 "K6_A1+irq-prefork-bit0only|$IMG_IF|IPOD_IDENTIFY=$ID_IF|IPOD_SMART=$SM_IF|IPOD_ATA_IRQ_BITS=0x01"
 "K7_J1+no-devirq-after-nondata|$IMG_HI|$B|IPOD_ATA_BUSY_MS=3000|IPOD_ATA_BUSY_STATUS=0xff|IPOD_ATA_DEVIRQ_NONDATA=0"
 "K8_I2+devirq-late8000ms|$IMG_HI|$B|IPOD_ATA_MEDIA_READY_MS=1318|IPOD_ATA_DEVIRQ_DELAY_MS=8000"
)
n=0
for c in "${cases[@]}"; do
  IFS='|' read -r name img envs <<< "$c"
  [[ $name =~ $ONLY ]] || continue
  if [ -n "$envs" ]; then IFS='|' read -r -a ev <<< "${c#*|*|}"; else ev=(); fi
  $R "$name" "$img" "${ev[@]}" > /dev/null 2>&1 &
  sleep 0.3
  n=$((n + 1))
  if [ $((n % JOBS)) -eq 0 ]; then wait; fi
done
wait
for c in "${cases[@]}"; do
  name=${c%%|*}; [[ $name =~ $ONLY ]] || continue
  d=$F/runs-$OS/$name
  echo "== $name"; if [ -f "$d/SKIPPED.txt" ]; then head -1 "$d/SKIPPED.txt"; else tail -3 "$d/summary.txt"; fi
done | tee "$F/runs-$OS/matrix-summary.txt"

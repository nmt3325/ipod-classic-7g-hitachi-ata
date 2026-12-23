#!/bin/bash
# Run one emulation case on the FORKED emulator:
#   [OS=rockbox|stock204|stock205|reprise204|reprise205] forks/run_case_fork.sh <case> <disk-image> [VAR=value ...]
#
# QEMU = forks/smspiegel-build/qemu-system-arm, built from smspiegel/qemu-ipod-classic
# @173ef45c97 (= mica-angeli/qemu-ipod-classic @8eedfb97a6 + 2 commits) with
# forks/patches/qemu-drive-profile-fork.patch applied (the drive-profile block of
# ../patches/qemu-drive-profile.patch ported to the fork + forks/patches/add_irq_model.py).
# VARs go to QEMU's environment exactly as in ../run_case.sh (IPOD_IDENTIFY,
# IPOD_SMART, IPOD_ATA_STRICT, IPOD_ATA_NO_LBA48, IPOD_ATA_BUSY_MS, ...) plus the
# interrupt-model knobs IPOD_ATA_IRQ_BITS, IPOD_ATA_DEVIRQ_NONDATA, IPOD_ATA_DEVIRQ_DELAY_MS.
#
# OS images are never shipped.  Rockbox = the user's own Rockbox 4.0 build
# (images/rockbox.bin, taken from the user's disk).  The Apple-based ones are
# looked up in $INPUTS (default forks/inputs/, see forks/INPUTS.md):
#   stock204   stock204/{osos-body.bin,sysinfo.bin}      osos-body = prepare_stock_204.py output
#   stock205   stock205/{osos-body.bin,sysinfo.bin}      osos-body = decrypted IMG1 minus 0x800 header
#   reprise204 reprise204/{reprise-body.bin,reprise-payload.bin,sysinfo.bin}   payload @0x08b33000
#   reprise205 reprise205/{reprise-body.bin,reprise-payload.bin,sysinfo.bin}   payload @0x08b3c000
# A missing input makes the case SKIPPED (reason in runs-<OS>/<case>/SKIPPED.txt), exit 0.
#
# Writes forks/runs-<OS>/<case>/{env.txt, ata.log, qemu.stderr, monitor.log, shot-XXs.png, summary.txt}.
# The disk image is opened with -snapshot: the image file itself is never modified.
set -uo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
EMU=$ROOT/60_emulation
F=$EMU/forks
QEMU=$F/smspiegel-build/qemu-system-arm
OS=${OS:-rockbox}
IN=${INPUTS:-$F/inputs}
case=$1; img=$2; shift 2
RUN=$F/runs-$OS/$case
rm -rf "$RUN"; mkdir -p "$RUN"
MACH=iPod-Classic; EXTRA=(); OSENV=()
need() {
  for f; do
    if [ ! -f "$f" ]; then
      { echo "SKIPPED: missing input $f"; echo "see $F/INPUTS.md"; } > "$RUN/SKIPPED.txt"
      cat "$RUN/SKIPPED.txt"; exit 0
    fi
  done
}
case $OS in
  rockbox)
    KERNEL=$EMU/images/rockbox.bin; DEFDUR=34; DEFSHOTS="4 8 12 16 20 26 32" ;;
  stock204|stock205)
    need "$IN/$OS/osos-body.bin" "$IN/$OS/sysinfo.bin"
    KERNEL=$IN/$OS/osos-body.bin; MACH="iPod-Classic,sysinfo=$IN/$OS/sysinfo.bin"
    OSENV=(DISP_ALPHA=1 SM1_IRQ=1 SM1_SYNC=1)
    DEFDUR=100; DEFSHOTS="5 10 15 20 25 30 35 40 50 60 75 90" ;;
  reprise204|reprise205)
    need "$IN/$OS/reprise-body.bin" "$IN/$OS/reprise-payload.bin" "$IN/$OS/sysinfo.bin"
    if [ "$OS" = reprise204 ]; then PAY=0x08b33000; else PAY=0x08b3c000; fi
    KERNEL=$IN/$OS/reprise-body.bin; MACH="iPod-Classic,sysinfo=$IN/$OS/sysinfo.bin"
    EXTRA=(-device "loader,file=$IN/$OS/reprise-payload.bin,addr=$PAY,force-raw=on")
    OSENV=(DISP_ALPHA=1 SM1_IRQ=1 SM1_SYNC=1)
    DEFDUR=100; DEFSHOTS="5 10 15 20 25 30 35 40 50 60 75 90" ;;
  *) echo "unknown OS=$OS" >&2; exit 2 ;;
esac
DUR=${DUR:-$DEFDUR}
SHOTS=${SHOTS:-$DEFSHOTS}
{
  echo "case=$case"; echo "os=$OS"; echo "image=$img"; echo "date=$(date -Is)"
  echo "qemu=$QEMU ($(sha256sum "$QEMU" | cut -c1-16))"
  echo "kernel=$KERNEL ($(sha256sum "$KERNEL" | cut -c1-16))"
  echo "machine=$MACH"
  for kv in "${OSENV[@]}"; do echo "osenv $kv"; done
  for kv in "$@"; do echo "env $kv"; done
} > "$RUN/env.txt"
start=$(date +%s.%N)
{
  prev=0
  for t in $SHOTS; do sleep $((t - prev)); prev=$t; echo "screendump $RUN/shot-$(printf %02d "$t")s.ppm"; done
  sleep $((DUR - prev)); echo quit
} | env -i PATH=/usr/bin:/bin HOME="$HOME" IPOD_ATA_LOG="$RUN/ata.log" "${OSENV[@]}" "$@" \
    "$QEMU" -M "$MACH" -kernel "$KERNEL" "${EXTRA[@]}" \
    -drive "if=ide,format=raw,file=$img,file.locking=off" -snapshot \
    -audio none -display none -serial null -monitor stdio > "$RUN/monitor.log" 2> "$RUN/qemu.stderr"
echo "exit=$? wall=$(echo "$(date +%s.%N) - $start" | bc)" >> "$RUN/env.txt"
/usr/bin/python3 - "$RUN" <<'PYEOF'
import glob, os, struct, sys, zlib, hashlib
run = sys.argv[1]
def read_ppm(p):
    b = open(p, 'rb').read(); parts = b.split(b'\n', 3)
    w, h = map(int, parts[1].split()); return w, h, parts[3]
def write_png(p, w, h, d):
    raw = bytearray()
    for y in range(h):
        raw.append(0); raw += d[y * w * 3:(y + 1) * w * 3]
    ch = lambda t, x: struct.pack('>I', len(x)) + t + x + struct.pack('>I', zlib.crc32(t + x) & 0xffffffff)
    open(p, 'wb').write(b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + ch(b'IDAT', zlib.compress(bytes(raw), 9)) + ch(b'IEND', b''))
lines = []
for p in sorted(glob.glob(os.path.join(run, '*.ppm'))):
    w, h, d = read_ppm(p)
    lit = sum(1 for i in range(0, len(d), 3) if d[i:i+3] != b'\0\0\0')
    write_png(p[:-4] + '.png', w, h, d)
    lines.append('%s %dx%d lit=%d sha=%s' % (os.path.basename(p)[:-4], w, h, lit, hashlib.sha256(d).hexdigest()[:16]))
    os.remove(p)
p = os.path.join(run, 'ata.log')
log = open(p, errors='replace').read().splitlines() if os.path.exists(p) else []
cmds = [l for l in log if ' CMD ' in l]
aborts = [l for l in log if 'ABORT' in l]
lines.append('ata.log lines=%d cmd-lines=%d abort-lines=%d' % (len(log), len(cmds), len(aborts)))
inj = [l for l in log if 'INJECTED' in l]
errs = [l for l in log if '<-- ERROR' in l]
srst = [l for l in log if 'SRST=1' in l]
if inj or errs or srst:
    lines.append('injected=%d error-irqs=%d srst=%d' % (len(inj), len(errs), len(srst)))
mask = [l for l in log if 'REG ATA_IRQ_MASK' in l]
dev = [l for l in mask if 'DEVICE interrupt' in l]
model = [l for l in log if 'IRQ MODEL:' in l]
lines.append('irq: mask-write-lines=%d bit2-waits=%d irq-model-events=%d' % (len(mask), len(dev), len(model)))
open(os.path.join(run, 'summary.txt'), 'w').write('\n'.join(lines) + '\n')
print('\n'.join(lines))
PYEOF

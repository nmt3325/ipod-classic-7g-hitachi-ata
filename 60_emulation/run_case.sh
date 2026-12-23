#!/bin/bash
# Run one emulation case:  run_case.sh <case-name> <disk-image> [VAR=value ...]
# VARs are passed to QEMU's environment (IPOD_IDENTIFY, IPOD_SMART, IPOD_ATA_STRICT,
# IPOD_ATA_NO_LBA48, IPOD_ATA_BUSY_MS, ...; see patches/drive_profile_block.c).
# Writes runs/<case>/{env.txt, ata.log, qemu.stderr, monitor.log, shot-XXs.png, summary.txt}
# The OS under test is the user's Rockbox 4.0 build (images/rockbox.bin); the
# disk image is opened with -snapshot, so the image file itself is never modified.
set -uo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
EMU=$ROOT/60_emulation
QEMU=$EMU/qemu-build/qemu-system-arm
case=$1; img=$2; shift 2
RUN=$EMU/runs/$case
rm -rf "$RUN"; mkdir -p "$RUN"
DUR=${DUR:-34}
SHOTS=${SHOTS:-"4 8 12 16 20 26 32"}
{
  echo "case=$case"; echo "image=$img"; echo "date=$(date -Is)"
  echo "qemu=$QEMU ($(sha256sum "$QEMU" | cut -c1-16))"
  echo "kernel=$EMU/images/rockbox.bin ($(sha256sum "$EMU/images/rockbox.bin" | cut -c1-16))"
  for kv in "$@"; do echo "env $kv"; done
} > "$RUN/env.txt"
true
start=$(date +%s.%N)
{
  prev=0
  for t in $SHOTS; do sleep $((t - prev)); prev=$t; echo "screendump $RUN/shot-$(printf %02d "$t")s.ppm"; done
  sleep $((DUR - prev)); echo quit
} | env -i PATH=/usr/bin:/bin HOME="$HOME" IPOD_ATA_LOG="$RUN/ata.log" "$@" \
    "$QEMU" -M iPod-Classic -kernel "$EMU/images/rockbox.bin" \
    -drive "if=ide,format=raw,file=$img,file.locking=off" -snapshot \
    -display none -serial null -monitor stdio > "$RUN/monitor.log" 2> "$RUN/qemu.stderr"
echo "exit=$? wall=$(echo "$(date +%s.%N) - $start" | bc)" >> "$RUN/env.txt"
/usr/bin/python3 - "$RUN" <<'EOF'
import glob, os, struct, sys, zlib, hashlib, re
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
log = open(os.path.join(run, 'ata.log')).read().splitlines() if os.path.exists(os.path.join(run, 'ata.log')) else []
cmds = [l for l in log if ' CMD ' in l or 'cmd=' in l]
aborts = [l for l in log if 'ABORT' in l]
inj = [l for l in log if 'INJECTED' in l]
errs = [l for l in log if '<-- ERROR' in l]
srst = [l for l in log if 'SRST=1' in l]
lines.append('ata.log lines=%d cmd-lines=%d abort-lines=%d' % (len(log), len(cmds), len(aborts)))
if inj or errs or srst:
    lines.append('injected=%d error-irqs=%d srst=%d' % (len(inj), len(errs), len(srst)))
open(os.path.join(run, 'summary.txt'), 'w').write('\n'.join(lines) + '\n')
print('\n'.join(lines))
EOF

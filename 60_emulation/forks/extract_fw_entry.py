#!/usr/bin/env python3
"""Extract named entries (osos, aupd, rsrc, hash) from an iPod Classic firmware
partition image through the partition's own index -- read-only, nothing is decrypted.

    extract_fw_entry.py <firmware-partition.img> <outdir> [name ...]     (default: osos aupd)
    extract_fw_entry.py --offset 0x3f000 <whole-disk.img> <outdir> osos  (partition inside a disk image)

Inputs that work (all read-only):
  * the user's own firmware partition, 20_iflash/disk/firmware-192MiB.img
    (= IPSW 2.0.4 entry for entry, see 50_analysis/out/ipsw_compare.txt)
  * Firmware-35.9.0.4 (2.0.4) or Firmware-38.9.0.5 (2.0.5) out of the Apple .ipsw (a zip)
  * a whole disk image with --offset = start of the firmware partition in bytes
    (iPod Classic MBR counts 4096-byte blocks: block 63 -> 0x3f000)

Extent: an IMG1 ("8702") entry is written whole -- 0x800 header + DataLength (header word
+0x10: body + 0x80 signature + certificate chain).  Apple's index stores DataLength - 0x800
as the length, 0x1000 bytes short of the image, so cutting at the index length would lose
the end of the body, the signature and the certificates (the first version of this script
did that).  For the user's applied aupd the index length was rewritten to the IMG1 size
rounded up to 16 (0x11d8c0); the 13 zero bytes after the IMG1 are not written out.

Output: <outdir>/<name>.img1 (still ENCRYPTED for osos/aupd) and a line per entry with
lengths and sha256 -- of the whole IMG1, and of header+body (what RepriseOS `firmware
extract` writes and pins for 2.0.5).  The .img1 files are what `reprise decrypt --input`
and `wInd3x decrypt` take (see forks/INPUTS.md).
"""
import argparse
import hashlib
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '50_analysis'))
from disk_compare import parse_fw_header, parse_index  # noqa: E402

# sha256 (first 16 hex digits) of the whole ENCRYPTED IMG1s as stored in the official
# partitions (50_analysis/out/ipsw_compare.txt) -- lets the user check what was extracted.
KNOWN = {
    '190ec50a1c25d79d': 'osos 2.0.4 (Firmware-35.9.0.4; identical in the user\'s partition)',
    'f1003235b7e1dbce': 'aupd 2.0.4 (Firmware-35.9.0.4; identical in the user\'s partition)',
    'a0bc3cabd662c313': 'osos 2.0.5 (Firmware-38.9.0.5)',
    'f95b50f9a65aa8c9': 'aupd 2.0.5 (Firmware-38.9.0.5)',
    '322f784ae0d6a2d4': 'rsrc 2.0.4',
    'bc1155f568d2cff8': 'rsrc 2.0.5',
    'f47a8ec3e9aff231': 'hash (2.0.4 and 2.0.5)',
}
# header+body, as pinned by RepriseOS firmware/apple.json (@141d73af02) for 2.0.5
REPRISE_PINS = {
    '3ef43a0fb223b28f': 'RepriseOS pin: encrypted osos 2.0.5',
    'c49b4796d9370b80': 'RepriseOS pin: encrypted aupd 2.0.5',
}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--offset', default='0', help='byte offset of the firmware partition (default 0)')
    ap.add_argument('image')
    ap.add_argument('outdir')
    ap.add_argument('names', nargs='*', default=['osos', 'aupd'])
    a = ap.parse_args()
    off = int(a.offset, 0)
    with open(a.image, 'rb') as f:
        f.seek(off)
        head = f.read(0x6000)
        h = parse_fw_header(head)
        idx = parse_index(head, h.get('index_offset', 0x5000))
        os.makedirs(a.outdir, exist_ok=True)
        found = set()
        for e in idx:
            name = e.get('name')
            if not name or name not in a.names or e['len'] == 0:
                continue
            f.seek(off + e['devOffset'])
            hdr = f.read(0x800)
            if hdr[:4] == b'8702':
                body_len, data_len = struct.unpack_from('<II', hdr, 12)
                total = 0x800 + data_len
                body_end = 0x800 + ((body_len + 15) & ~15)
            else:
                total = e['len']
                body_end = None
            f.seek(off + e['devOffset'])
            data = f.read(total)
            if len(data) != total:
                sys.exit('%s: short read for %s' % (a.image, name))
            sha = hashlib.sha256(data).hexdigest()
            out = os.path.join(a.outdir, name + '.img1')
            with open(out, 'xb') as o:
                o.write(data)
            found.add(name)
            line = '%-4s off=0x%08x idxlen=0x%08x written=0x%08x sha256=%s  %s' % (
                name, e['devOffset'], e['len'], total, sha[:16], KNOWN.get(sha[:16], 'unknown image'))
            if body_end:
                hb = hashlib.sha256(data[:body_end]).hexdigest()[:16]
                line += '\n     header+body=0x%08x sha256=%s  %s' % (body_end, hb, REPRISE_PINS.get(hb, '(no RepriseOS pin)'))
            print(line + '\n     -> ' + out)
    missing = set(a.names) - found
    if missing:
        sys.exit('not in the index: %s' % ' '.join(sorted(missing)))


if __name__ == '__main__':
    main()

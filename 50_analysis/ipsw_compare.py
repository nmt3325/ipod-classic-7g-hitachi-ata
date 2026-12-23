#!/usr/bin/env python3
"""Compare the user's firmware partition with the official IPSW firmware images, entry by
entry through the partition's own index (read-only).

    python3 50_analysis/ipsw_compare.py 20_iflash/disk/firmware-192MiB.img \\
        30_reference/ipsw/extracted/Firmware-35.9.0.4 30_reference/ipsw/extracted/Firmware-38.9.0.5 \\
        > 50_analysis/out/ipsw_compare.txt

Extent of an entry: an IMG1 ("8702") entry occupies 0x800 (header) + DataLength bytes, where
DataLength is header word +0x10 (= body + 0x80 signature + certificate chain; wInd3x
pkg/image/image.go).  In Apple's index the length field of an IMG1 entry is DataLength - 0x800,
i.e. 0x1000 bytes SHORT of the stored image -- the next entry starts on the first 4 KiB page
past 0x800 + DataLength.  Comparing only `len` bytes would skip the end of the body, the
signature and the certificates, so this script uses 0x800 + DataLength.  Non-IMG1 entries
(rsrc, hash) use the index length (the IPSW file ends exactly at hash + 0x1000).

Cross-check: for 2.0.5 the header+body part (0x800 + round16(BodyLength)) must match the
sha256 that RepriseOS pins for the encrypted osos/aupd (firmware/apple.json, @141d73af02).
"""
import hashlib
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from disk_compare import parse_fw_header, parse_index  # noqa: E402

REPRISE_205 = {  # firmware/apple.json ipsw.encrypted_osos / encrypted_aupd (header + body)
    'osos': (10634496, '3ef43a0fb223b28fa93d9a9240e32cb0932ce73eba1f9e1cbaecffbd93281124'),
    'aupd': (1166416, 'c49b4796d9370b80713b3eaaa0c8053388a6efd568a1f2cce9631c276c817d27'),
}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def img1_fields(hd):
    ep, body_len, data_len, cert_off, cert_len = struct.unpack_from('<5I', hd, 8)
    return dict(fmt=hd[7], body_len=body_len, data_len=data_len, cert_off=cert_off, cert_len=cert_len,
                total=0x800 + data_len, body_end=0x800 + ((body_len + 15) & ~15))


def entries(path):
    b = open(path, 'rb').read()
    h = parse_fw_header(b)
    idx = parse_index(b, h.get('index_offset', 0x5000))
    out = {}
    for e in idx:
        name = e.get('name')
        if not name or name == '\0' * 4 or e.get('chikuma_flags') == 0xffff or e['len'] == 0:
            continue
        off = e['devOffset']
        rec = dict(off=off, idxlen=e['len'], flags=e.get('chikuma_flags'), raw=e['raw'], img1=None)
        if b[off:off + 4] == b'8702':
            f = img1_fields(b[off:off + 0x800])
            rec['img1'] = f
            rec['extent'] = f['total']
            rec['data'] = b[off:off + f['total']]
            rec['headbody'] = b[off:off + f['body_end']]
        else:
            rec['extent'] = e['len']
            rec['data'] = b[off:off + e['len']]
        rec['sha256'] = sha(rec['data'])
        out[name] = rec
    return b, h, idx, out


def show(n, e, extra=''):
    s = '  %-4s off=0x%08x idxlen=0x%08x extent=0x%08x sha256=%s' % (n, e['off'], e['idxlen'], e['extent'], e['sha256'][:16])
    if e['img1']:
        f = e['img1']
        s += ' [IMG1 fmt %d body=0x%x data=0x%x cert@0x%x+0x%x; idxlen %s DataLength-0x800]' % (
            f['fmt'], f['body_len'], f['data_len'], f['cert_off'], f['cert_len'],
            '==' if e['idxlen'] == f['data_len'] - 0x800 else '!=')
    print(s + extra)


def main():
    user, refs = sys.argv[1], sys.argv[2:]
    ub, uh, uidx, ue = entries(user)
    print('user', user, 'size', len(ub), 'header', uh)
    for n, e in ue.items():
        show(n, e)
    last_end = max(e['off'] + max(e['extent'], e['idxlen']) for e in ue.values())
    for r in refs:
        rb, rh, ridx, re_ = entries(r)
        tag = os.path.basename(r)
        print('ref', tag, 'size', len(rb), 'header', rh)
        for n, e in re_.items():
            u = ue.get(n)
            same = bool(u) and u['sha256'] == e['sha256']
            show(n, e, '  user:%s' % ('IDENTICAL' if same else ('differs' if u else 'absent')))
            if n in REPRISE_205 and e['img1'] and '38.9.0.5' in tag:
                want_len, want_sha = REPRISE_205[n]
                hb = e['headbody']
                print('    header+body 0x%x B sha256=%s -> RepriseOS pin (%d B): %s' % (
                    len(hb), sha(hb)[:16], want_len, 'MATCH' if (len(hb), sha(hb)) == (want_len, want_sha) else 'MISMATCH'))
        print('  header 0..0x5000 identical to user: %s' % (rb[:0x5000] == ub[:0x5000]))
        for i, (a, b) in enumerate(zip(uidx, ridx)):
            if a['raw'] != b['raw']:
                print('  index slot %d differs: user %s / ref %s' % (i, a['raw'], b['raw']))
        # the applied updater: the user's index length vs the IMG1's own size
        u, rr = ue.get('aupd'), re_.get('aupd')
        if u and rr and u['img1'] and rr['img1']:
            t = rr['img1']['total']
            ua = ub[u['off']:u['off'] + t]
            print('  aupd: user idxlen 0x%x (flags %s) vs IMG1 total 0x%x; user aupd[:0x%x] == %s aupd: %s; user idxlen == round16(total): %s; bytes after the IMG1 up to idxlen: %s' % (
                u['idxlen'], u['flags'], t, t, tag, ua == rr['data'],
                u['idxlen'] == (t + 15) & ~15, ub[u['off'] + t:u['off'] + u['idxlen']].hex() or '-'))
    blocks = [o for o in range(last_end + (-last_end) % 4096, len(ub), 4096) if any(ub[o:o + 4096])]
    print('user partition after the last entry (0x%x): %d non-zero 4K blocks%s' % (
        last_end, len(blocks), (' first 0x%x last 0x%x' % (blocks[0], blocks[-1])) if blocks else ''))


if __name__ == '__main__':
    main()

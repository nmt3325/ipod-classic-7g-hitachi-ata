#!/usr/bin/env python3
"""Wrap a decrypted osos body into the plaintext IMG1 form RepriseOS pins, so it can be
checked against the pinned sha256 (and fed to the fork's prepare_stock_204.py).

    wrap_body.py <encrypted osos.img1> <decrypted body or decrypted IMG1> <out.img1>

<decrypted> is either the body alone (what `reprise decrypt --input osos.img1` writes:
round16(BodyLength) bytes, final AES block included) or a 0x800-byte header followed by that
body (e.g. wInd3x output); the header is dropped either way.  The new header is the one
RepriseOS's Ipsw::wrap_plaintext() builds (host/crates/reprise-bundle/src/preparation/ipsw.rs,
@141d73af02): "87021.0\\x02", the entry word copied from the encrypted header, the body length
at +0x0c/+0x10/+0x14, zeros to 0x800.

Pins: 2.0.5 osos.bin 660eb6ff... (firmware/apple.json, this exact form).  2.0.4 osos.bin
5841de64... (ghidra/profiles/classic7g-2.0.4.json, also what prepare_stock_204.py checks) --
that it was built with the same header is ASSUMED, not verified.
"""
import hashlib
import struct
import sys

PINS = {
    '660eb6ff5f498bb1a75e85f1f9921bf0c753525a8bca9b4fa47ed260e5ad0f1e': 'osos.bin 2.0.5 (RepriseOS apple.json)',
    '5841de6479f3a655102745fdb20e153ef99c4ef413314ccdb9a4721cace9a36e': 'osos.bin 2.0.4 (RepriseOS classic7g-2.0.4.json / prepare_stock_204.py)',
}


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    enc = open(sys.argv[1], 'rb').read(0x800)
    if enc[:4] != b'8702':
        sys.exit('%s: not an IMG1' % sys.argv[1])
    body_len = (struct.unpack_from('<I', enc, 12)[0] + 15) & ~15
    dec = open(sys.argv[2], 'rb').read()
    if len(dec) == 0x800 + body_len:
        dec = dec[0x800:]
    if len(dec) != body_len:
        sys.exit('%s: %d bytes; expected the body (%d) or header+body (%d)' % (
            sys.argv[2], len(dec), body_len, 0x800 + body_len))
    hdr = bytearray(0x800)
    hdr[0:8] = b'87021.0\x02'
    hdr[8:12] = enc[8:12]
    for o in (12, 16, 20):
        struct.pack_into('<I', hdr, o, body_len)
    img = bytes(hdr) + dec
    with open(sys.argv[3], 'xb') as f:
        f.write(img)
    s = hashlib.sha256(img).hexdigest()
    print('%s: %d bytes sha256=%s  %s' % (sys.argv[3], len(img), s[:16], PINS.get(s, 'matches no pin')))


if __name__ == '__main__':
    main()

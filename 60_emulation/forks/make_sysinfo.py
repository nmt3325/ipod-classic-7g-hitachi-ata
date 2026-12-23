#!/usr/bin/env python3
"""Write the 0x120-byte SysInfo block for the fork's `-M iPod-Classic,sysinfo=FILE`.

Two modes:

  1) From the device's own SysCfg (preferred):

       make_sysinfo.py --from-syscfg nor.bin sysinfo-device.bin
       make_sysinfo.py --from-syscfg nor.bin --reprise-overrides sysinfo-reprise.bin

     nor.bin is a 1 MiB NOR backup (RepriseOS `reprise nor-dump`, or the nor.bin /
     syscfg.bin backup the RepriseOS installer keeps); SysCfg sits at offset 0.  A file
     that holds only the SysCfg block works too.  This is a line-for-line port of
     RepriseOS host/crates/reprise-device/src/syscfg.rs (SysCfg::parse) and
     host/crates/reprise-bundle/src/assembly.rs (sysinfo(), repriseos @141d73af02):
       SysCfg header  'gfCS' (0x53436667), size, 0x2000, 0x10001, 0, record count;
                      24-byte header, 20-byte records (tag stored byte-reversed + 16 B)
       SysInfo consts +0x00 'IsyS'  +0x04 4  +0xe0 0x04000000  +0xe4 0x08000000
                      +0xe8 0x40000  +0xec 0x22000000  +0xf0 0x100000  +0xf4 0x24000000
                      +0x118 'nsrv'  +0x88 "NA\\0"
       copied tags    SrNm[0:16]->+0x18  FwId[4:12]->+0x38  HwVr[4:8]->+0x84
                      Codc[0:4]->+0x104  SwVr[0:16]->+0x108  Mod#[0:16]->+0x98
                      Regn[4:8]->+0x92 (only when Regn starts with 01 00)
     --reprise-overrides additionally writes what RepriseOS's companion writes over that
     slot (firmware/apple.json): +0x84 = 0x00130300 (sysinfo_hardware_version) and
     +0x11c = 0x01808003 (sysinfo_loader_version).  Whether Apple's own loader writes the
     same +0x11c value is UNVERIFIED; RepriseOS reconstructs it, it is not a dump.

  2) Synthetic stand-in (ASSUMPTION, not device data):

       make_sysinfo.py --hwid 0x00130300 sysinfo-synthetic.bin

     Fills only what the fork documents as read on the boot path
     (include/hw/arm/ipod_classic/ipod_classic.h, S5L8702_SYSINFO_*): 'IsyS' at +0x00,
     hardware id at +0x84 (the osos demands id >> 16 == 0x13; the fork's run7g.sh notes that
     2.0.x reboots into "softupdt" unless the low half is 0x300 or more -- measured there for
     2.0.5, UNVERIFIED for 2.0.4), DRAM size 0x04000000 at +0xe0, DRAM base 0x08000000 at
     +0xe4.  Serial, model and FireWire GUID stay zero, so anything keyed to them (iTunesDB
     hash, music library) will not match.  The fork synthesizes the same three fields with
     hw id 0x00130000 when sysinfo= is omitted.

The output is written with mode 'x' (never overwrites).  Nothing is sent to the device.
"""
import argparse
import struct
import sys

SIZE = 0x120
SYSCFG_MAGIC = 0x53436667          # bytes 'gfCS'
SYSCFG_MAX = 0x2000
SYSCFG_HEADER = 24
REPRISE_HW_VERSION = 0x00130300    # firmware/apple.json sysinfo_hardware_version (1245952)
REPRISE_LOADER_VERSION = 0x01808003  # firmware/apple.json sysinfo_loader_version (25198595)


def word(b, off):
    return struct.unpack_from('<I', b, off)[0]


def parse_syscfg(data):
    """Port of SysCfg::declared_size + SysCfg::parse (reprise-device/src/syscfg.rs)."""
    if len(data) < SYSCFG_HEADER:
        raise ValueError('Truncated SysCfg header')
    if (word(data, 0) != SYSCFG_MAGIC or word(data, 8) != 0x2000
            or word(data, 12) != 0x10001 or word(data, 16) != 0):
        raise ValueError('Unsupported SysCfg header (expected "gfCS" at offset 0)')
    size, count = word(data, 4), word(data, 20)
    if (not SYSCFG_HEADER <= size <= SYSCFG_MAX or count > (SYSCFG_MAX - SYSCFG_HEADER) // 20
            or size != SYSCFG_HEADER + count * 20):
        raise ValueError('Invalid SysCfg size or record count')
    if len(data) < size:
        raise ValueError('Truncated SysCfg records')
    entries = {}
    for off in range(SYSCFG_HEADER, size, 20):
        rec = data[off:off + 20]
        tag = bytes(reversed(rec[:4]))
        if not all(0x21 <= c <= 0x7e for c in tag):
            raise ValueError('Invalid SysCfg tag')
        tag = tag.decode('ascii')
        if tag in entries:
            raise ValueError('Duplicate SysCfg tag %s' % tag)
        entries[tag] = bytes(rec[4:20])
    return entries


def sysinfo_from_syscfg(entries):
    """Port of sysinfo() (reprise-bundle/src/assembly.rs)."""
    b = bytearray(SIZE)
    for off, val in ((0, 0x53797349), (4, 4), (0xe0, 0x04000000), (0xe4, 0x08000000),
                     (0xe8, 0x40000), (0xec, 0x22000000), (0xf0, 0x100000),
                     (0xf4, 0x24000000), (0x118, 0x7672736e)):
        struct.pack_into('<I', b, off, val)
    b[0x88:0x8b] = b'NA\0'
    for tag, start, length, dest in (('SrNm', 0, 16, 0x18), ('FwId', 4, 8, 0x38),
                                     ('HwVr', 4, 4, 0x84), ('Codc', 0, 4, 0x104),
                                     ('SwVr', 0, 16, 0x108), ('Mod#', 0, 16, 0x98)):
        if tag not in entries:
            raise ValueError('Missing SysCfg tag: %s' % tag)
        b[dest:dest + length] = entries[tag][start:start + length]
    regn = entries.get('Regn')
    if regn is not None and regn[:2] == b'\x01\x00':
        b[0x92:0x96] = regn[4:8]
    return b


def text(raw):
    return raw.split(b'\0', 1)[0].decode('ascii', 'replace')


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument('--from-syscfg', metavar='NOR_OR_SYSCFG',
                     help='1 MiB NOR backup or bare SysCfg block (SysCfg at offset 0)')
    src.add_argument('--hwid', help='synthetic mode: hardware id, e.g. 0x00130300 (ASSUMPTION)')
    ap.add_argument('--reprise-overrides', action='store_true',
                    help='with --from-syscfg: +0x84=0x00130300, +0x11c=0x01808003 as RepriseOS does')
    ap.add_argument('--dram-size', default='0x04000000', help='synthetic mode only')
    ap.add_argument('--dram-base', default='0x08000000', help='synthetic mode only')
    ap.add_argument('out')
    a = ap.parse_args()

    if a.from_syscfg:
        with open(a.from_syscfg, 'rb') as f:
            data = f.read(0x100000 + 1)
        if len(data) > 0x100000:
            ap.exit(1, '%s: larger than 1 MiB, not a NOR backup\n' % a.from_syscfg)
        try:
            entries = parse_syscfg(data)
            b = sysinfo_from_syscfg(entries)
        except ValueError as e:
            ap.exit(1, '%s: %s\n' % (a.from_syscfg, e))
        hw = word(entries['HwVr'], 4)
        if a.reprise_overrides:
            struct.pack_into('<I', b, 0x84, REPRISE_HW_VERSION)
            struct.pack_into('<I', b, 0x11c, REPRISE_LOADER_VERSION)
        serial = text(entries['SrNm'])
        note = ('model %s, serial ...%s, HwVr 0x%08x, SwVr %s, %d SysCfg records%s'
                % (text(entries['Mod#']), serial[-3:], hw, text(entries['SwVr']), len(entries),
                   '; RepriseOS overrides applied (+0x84=0x%08x, +0x11c=0x%08x)'
                   % (REPRISE_HW_VERSION, REPRISE_LOADER_VERSION) if a.reprise_overrides else ''))
        if hw >> 16 != 0x13:
            print('warning: HwVr 0x%08x: the osos wants (id >> 16) == 0x13' % hw, file=sys.stderr)
    else:
        if a.reprise_overrides:
            ap.exit(1, '--reprise-overrides needs --from-syscfg\n')
        hw = int(a.hwid, 0)
        if hw >> 16 != 0x13:
            ap.exit(1, 'hardware id 0x%08x: the osos wants (id >> 16) == 0x13\n' % hw)
        b = bytearray(SIZE)
        b[0:4] = b'IsyS'
        struct.pack_into('<I', b, 0x84, hw)
        struct.pack_into('<I', b, 0xe0, int(a.dram_size, 0))
        struct.pack_into('<I', b, 0xe4, int(a.dram_base, 0))
        note = 'synthetic SysInfo, hw id 0x%08x (ASSUMPTION, not device data)' % hw
    assert len(b) == SIZE
    with open(a.out, 'xb') as f:
        f.write(b)
    print('%s: %s' % (a.out, note))


if __name__ == '__main__':
    main()

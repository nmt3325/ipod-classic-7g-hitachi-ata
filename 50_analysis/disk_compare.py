#!/usr/bin/env python3
"""Disk-structure comparison: Hitachi HTC368040H5CE00 vs iFlash Quad (iPod classic 7G).

Read-only: only reads the image files that were copied from the Mac.
Output: out/disk_compare.md (human readable) and out/disk_compare.json.

Inputs (relative to the investigation root):
  10_hitachi/disk/first-block.img              MBR block of the Hitachi BEFORE reconstruction
  10_hitachi/disk/reconstructed-first-block.img MBR block written during reconstruction
  10_hitachi/disk/firmware-64MiB.img           old (pre-reconstruction) firmware partition
  10_hitachi/disk/data-first-1MiB.img          first 1 MiB of the old FAT32 data partition
  20_iflash/disk/first-block.img               iFlash MBR block
  20_iflash/disk/firmware-192MiB.img           iFlash firmware partition (also written to Hitachi)
  10_hitachi/ata/identify_info.bin, 20_iflash/ata/identify_info.bin (capacity)

Field layouts used:
  * MBR: standard PC MBR; on iPod classic the LBA fields are in 4096-byte units
    (qemu-ipod-classic tools/ipod_classic/mkdisk6g4k.py, measured on retailOS 6G).
  * firmware partition: STOP banner, "]ih[" header at 0x100 (ipodpatcher), image
    index of 40-byte entries (ipodpatcher read_directory(); Chikuma "IpodFirmwareFS").
  * IMG1 "8702" header: rockbox utils/mks5lboot/mks5lboot.h struct Im3Info.
  * FAT BPB: Microsoft FAT spec.
"""
import hashlib, json, os, struct, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, '50_analysis', 'out')
os.makedirs(OUT, exist_ok=True)
P = lambda *a: os.path.join(ROOT, *a)

BS = 4096  # iPod classic device block


def rd(path):
    with open(path, 'rb') as f:
        return f.read()


def sha(b):
    return hashlib.sha256(b).hexdigest()


def identify_capacity(path):
    """identify_info.bin is stored as big-endian words (Rockbox dump, see identify_compare.py)."""
    b = rd(path)
    w = [struct.unpack('>H', b[i:i + 2])[0] for i in range(0, 512, 2)]
    lba28 = w[60] | (w[61] << 16)
    lba48 = w[100] | (w[101] << 16) | (w[102] << 32) | (w[103] << 48)
    return lba28, lba48


def chs(b):
    h, s, c = b[0], b[1] & 0x3f, b[2] | ((b[1] & 0xc0) << 2)
    return (c, h, s)


def parse_mbr(b):
    sig = struct.unpack('<I', b[0x1b8:0x1bc])[0]
    ents = []
    for i in range(4):
        e = b[0x1be + 16 * i:0x1be + 16 * (i + 1)]
        boot, typ = e[0], e[4]
        start, size = struct.unpack('<II', e[8:16])
        ents.append(dict(slot=i + 1, boot=boot, chs_start=chs(e[1:4]), type=typ,
                         chs_end=chs(e[5:8]), start=start, size=size,
                         raw=e.hex()))
    return dict(disk_signature=sig, boot_sig=b[0x1fe:0x200].hex(), entries=ents,
                code_nonzero=any(b[:0x1b8]))


def edk2_valid_mbr(mbr, last_lba):
    """Re-implementation of EDK2 PartitionDxe PartitionValidMbr() logic."""
    if mbr['boot_sig'] != '55aa':
        return False, 'no 55AA'
    ok = False
    act = [e for e in mbr['entries'] if e['type'] != 0 and e['size'] != 0]
    for i, e in enumerate(act):
        ok = True
        end = e['start'] + e['size'] - 1
        if end > last_lba:
            return False, 'slot %d end %d > LastLba %d' % (e['slot'], end, last_lba)
        for f in act[i + 1:]:
            fend = f['start'] + f['size'] - 1
            if fend >= e['start'] and f['start'] <= end:
                return False, 'slot %d overlaps slot %d' % (e['slot'], f['slot'])
    return ok, 'valid' if ok else 'no used entries'


def parse_fw_header(b):
    banner = b[:0x100]
    h = dict(stop_banner=b'S T O P' in banner,
             copyright=banner[0x70:0xa0].split(b'-')[0].decode('latin1', 'replace'),
             hdr_magic=b[0x100:0x104].decode('latin1'),
             dir_offset=struct.unpack('<I', b[0x104:0x108])[0],
             u16_108=struct.unpack('<H', b[0x108:0x10a])[0],
             version=struct.unpack('<H', b[0x10a:0x10c])[0])
    # ipodpatcher: version 3 -> directory at dir_offset + 0x1000 (4 KiB sectors)
    h['index_offset'] = h['dir_offset'] + (0x1000 if h['version'] == 3 else 0x200)
    return h


def parse_index(b, off, n=12):
    ents = []
    for i in range(n):
        e = b[off + 40 * i: off + 40 * (i + 1)]
        medium = e[0:4]
        name_raw = e[4:8]
        name = name_raw[::-1].decode('latin1', 'replace')
        # ipodpatcher view
        idv, dev, ln, addr, eoff, ck, vers, load = struct.unpack('<8I', e[8:40])
        # Chikuma view: u16 flags, u16 off_hi, u32 off_lo, u32 len
        flags, off_hi = struct.unpack('<HH', e[8:12])
        ents.append(dict(slot=i, medium=medium.decode('latin1', 'replace'), name=name,
                         id=idv, devOffset=dev, len=ln, addr=addr, entryOffset=eoff,
                         chksum=ck, vers=vers, loadAddr=load, chikuma_flags=flags,
                         chikuma_off48=(off_hi << 32) | dev, raw=e.hex(),
                         used=medium in (b'!ATA', b'ATA!') and flags != 0xffff))
    return ents


def parse_img1(b):
    if b[:4] != b'8702':
        return None
    d = dict(ident=b[:4].decode(), version=b[4:7].decode('latin1'), enc_type=b[7])
    d['entry'], d['data_sz'] = struct.unpack('<II', b[8:16])
    if d['enc_type'] in (3, 4):
        d['sign_off'], d['cert_off'], d['cert_sz'] = struct.unpack('<III', b[16:28])
    d['info_sign'] = b[0x40:0x50].hex()
    return d


def fat_bpb(b):
    f = {}
    f['jmp'] = b[0:3].hex()
    f['oem'] = b[3:11].decode('latin1')
    (f['bytes_per_sector'], f['sec_per_clus'], f['reserved'], f['nfats'], f['root_ent'],
     f['tot16'], f['media'], f['fatsz16'], f['spt'], f['heads'], f['hidden'],
     f['tot32']) = struct.unpack('<HBHBHHBHHHII', b[11:36])
    if f['fatsz16'] == 0:  # FAT32
        (f['fatsz32'], f['ext_flags'], f['fsver'], f['root_clus'], f['fsinfo'],
         f['bkboot']) = struct.unpack('<IHHIHH', b[36:52])
        f['drv'], f['bootsig'] = b[64], b[66]
        f['volid'] = '%08x' % struct.unpack('<I', b[67:71])[0]
        f['label'] = b[71:82].decode('latin1')
        f['fstype'] = b[82:90].decode('latin1')
        f['reserved_0x34'] = b[0x34:0x40].hex()
    else:
        f['drv'], f['bootsig'] = b[36], b[38]
        f['volid'] = '%08x' % struct.unpack('<I', b[39:43])[0]
        f['label'] = b[43:54].decode('latin1')
        f['fstype'] = b[54:62].decode('latin1')
    f['sig55aa'] = b[510:512].hex()
    return f


def page_runs(b, chunk=0x1000):
    out, cur, start = [], None, 0
    for off in range(0, len(b), chunk):
        c = b[off:off + chunk]
        k = 'zero' if c.count(0) == len(c) else ('ff' if c.count(255) == len(c) else 'data')
        if k != cur:
            if cur is not None:
                out.append((start, off, cur))
            cur, start = k, off
    out.append((start, len(b), cur))
    return out


def main():
    md = []
    J = {}
    cap = {}
    for name, p in (('hitachi', '10_hitachi/ata/identify_info.bin'),
                    ('iflash', '20_iflash/ata/identify_info.bin')):
        l28, l48 = identify_capacity(P(p))
        cap[name] = dict(lba28=l28, lba48=l48, bytes=l28 * 512, blocks4k=l28 // 8,
                         rem512=l28 % 8, last4k=l28 // 8 - 1)
    J['capacity'] = cap
    md.append('# Disk structure comparison (generated by 50_analysis/disk_compare.py)\n')
    md.append('## Capacity from IDENTIFY\n')
    md.append('| drive | LBA28 sectors (w60-61) | LBA48 sectors (w100-103) | bytes | 4 KiB blocks | LastLba (4K) | remainder 512-B sectors |')
    md.append('|---|---|---|---|---|---|---|')
    for k, c in cap.items():
        md.append('| %s | %d | %d | %d | %d | %d | %d |' % (k, c['lba28'], c['lba48'], c['bytes'], c['blocks4k'], c['last4k'], c['rem512']))

    mbrs = {'hitachi_pre': ('10_hitachi/disk/first-block.img', 'hitachi'),
            'hitachi_reconstructed': ('10_hitachi/disk/reconstructed-first-block.img', 'hitachi'),
            'iflash': ('20_iflash/disk/first-block.img', 'iflash')}
    md.append('\n## MBR (block 0, LBA fields in 4096-byte units)\n')
    J['mbr'] = {}
    raw = {}
    for k, (p, drv) in mbrs.items():
        b = rd(P(p))
        raw[k] = b
        m = parse_mbr(b)
        m['sha256_block'] = sha(b)
        m['block_len'] = len(b)
        m['nonzero_after_512'] = any(b[512:])
        last = cap[drv]['last4k']
        m['edk2_valid_4k'] = edk2_valid_mbr(m, last)
        m['edk2_valid_512'] = edk2_valid_mbr(m, cap[drv]['lba28'] - 1)
        J['mbr'][k] = m
        md.append('### %s (`%s`)\n' % (k, p))
        md.append('- SHA-256 of 4096-byte block: `%s`; bytes 512..4095 non-zero: %s; boot code present: %s' % (m['sha256_block'], m['nonzero_after_512'], m['code_nonzero']))
        md.append('- disk signature (0x1B8): 0x%08x; 0x1FE: %s' % (m['disk_signature'], m['boot_sig']))
        md.append('- EDK2 PartitionValidMbr() with LastLba=%d (4K units): %s; with 512-B units: %s' % (last, m['edk2_valid_4k'], m['edk2_valid_512']))
        md.append('\n| slot | boot | type | CHS start | CHS end | start (4K) | size (4K) | end (4K, incl.) | start bytes | size bytes |')
        md.append('|---|---|---|---|---|---|---|---|---|---|')
        for e in m['entries']:
            if e['type'] == 0 and e['size'] == 0:
                md.append('| %d | - | empty | | | | | | | |' % e['slot'])
                continue
            md.append('| %d | 0x%02x | 0x%02x | %s | %s | %d | %d | %d | %d | %d (%.1f MiB) |' % (
                e['slot'], e['boot'], e['type'], e['chs_start'], e['chs_end'], e['start'], e['size'],
                e['start'] + e['size'] - 1, e['start'] * BS, e['size'] * BS, e['size'] * BS / 1048576))
        used = sorted([e for e in m['entries'] if e['size']], key=lambda e: e['start'])
        if used:
            tail = cap[drv]['blocks4k'] - (used[-1]['start'] + used[-1]['size'])
            md.append('\n- unallocated 4K blocks after last partition: %d; gap between partitions: %s' % (
                tail, [used[i + 1]['start'] - (used[i]['start'] + used[i]['size']) for i in range(len(used) - 1)]))
        md.append('')
    # byte diff reconstructed vs iflash
    d = [(i, raw['hitachi_reconstructed'][i], raw['iflash'][i]) for i in range(4096)
         if raw['hitachi_reconstructed'][i] != raw['iflash'][i]]
    J['mbr_diff_reconstructed_vs_iflash'] = [(hex(i), hex(a), hex(c)) for i, a, c in d]
    md.append('### Byte differences: reconstructed Hitachi MBR vs iFlash MBR\n')
    md.append('%d differing bytes: %s' % (len(d), ', '.join('0x%03x: %02x/%02x' % x for x in d)))
    md.append('\n(0x1C3-0x1C5 = CHS end of slot 1, 0x1CA-0x1CD = size of slot 1; everything else incl. the firmware-partition entry is identical)\n')

    # firmware partitions
    md.append('## Firmware partition\n')
    fws = {'iflash_192MiB(also written to Hitachi)': '20_iflash/disk/firmware-192MiB.img',
           'hitachi_pre_64MiB': '10_hitachi/disk/firmware-64MiB.img'}
    J['fw'] = {}
    fwraw = {}
    for k, p in fws.items():
        b = rd(P(p))
        fwraw[k] = b
        h = parse_fw_header(b)
        ents = parse_index(b, h['index_offset'])
        info = dict(path=p, size=len(b), sha256=sha(b), header=h)
        md.append('### %s (`%s`, %d bytes = %d 4K blocks)\n' % (k, p, len(b), len(b) // BS))
        md.append('- SHA-256: `%s`' % info['sha256'])
        md.append('- STOP banner: %s; "%s"' % (h['stop_banner'], h['copyright'].strip()))
        md.append('- header @0x100: magic `%s`, dir_offset 0x%x, u16@0x108 0x%04x, version %d -> index @0x%x' % (
            h['hdr_magic'], h['dir_offset'], h['u16_108'], h['version'], h['index_offset']))
        used = [e for e in ents if e['used']]
        info['index'] = ents
        if not used:
            md.append('- **index at 0x%x is empty (all %d slots zero)** -> IpodFirmwareFS would find no `osos`/`aupd`/`rsrc`: nothing bootable' % (
                h['index_offset'], len(ents)))
        else:
            md.append('\n| slot | medium | name | id | devOffset | len | end | addr | entryOffset | chksum | vers | loadAddr | IMG1 header |')
            md.append('|---|---|---|---|---|---|---|---|---|---|---|---|---|')
            prev_end = None
            for e in used:
                body = b[e['devOffset']:e['devOffset'] + e['len']]
                img = parse_img1(body[:0x800])
                e['img1'] = img
                e['sha256'] = sha(body)
                e['in_bounds'] = e['devOffset'] + e['len'] <= len(b)
                e['runs'] = [(hex(s), hex(t), kk) for s, t, kk in page_runs(body)][:8]
                chain = ''
                if prev_end is not None:
                    nxt = (prev_end + 0xfff) & ~0xfff
                    chain = ' (next page after prev = 0x%x, gap %d pages)' % (nxt, (e['devOffset'] - nxt) // 0x1000)
                prev_end = e['devOffset'] + e['len']
                imgs = ('8702 v%s enc_type %d entry 0x%x data_sz 0x%x sign_off 0x%x cert_off 0x%x cert_sz 0x%x' % (
                    img['version'], img['enc_type'], img['entry'], img['data_sz'], img.get('sign_off', 0),
                    img.get('cert_off', 0), img.get('cert_sz', 0))) if img else 'not IMG1 (first page: %s)' % e['runs'][0][2]
                md.append('| %d | %s | %s | %d | 0x%x%s | 0x%x | 0x%x | 0x%x | 0x%x | 0x%08x | 0x%x | 0x%08x | %s |' % (
                    e['slot'], e['medium'], e['name'], e['id'], e['devOffset'], chain, e['len'], prev_end, e['addr'],
                    e['entryOffset'], e['chksum'], e['vers'], e['loadAddr'], imgs))
            md.append('')
            for e in used:
                body = b[e['devOffset']:e['devOffset'] + e['len']]
                s32 = sum(body) & 0xffffffff
                e['bytesum32'] = s32
                ckm = ('index chksum 0x%08x, byte-sum 0x%08x -> %s' % (e['chksum'], s32, 'MATCH' if s32 == e['chksum'] else 'differs by 0x%x' % ((s32 - e['chksum']) & 0xffffffff))) if e['chksum'] else 'no checksum in index (IMG1 is signed)'
                md.append('- `%s` SHA-256 `%s`, in-bounds %s, %s, page map(first 8 runs) %s' % (e['name'], e['sha256'], e['in_bounds'], ckm, e['runs']))
                if e['name'] == 'rsrc':
                    for o in range(0, 0x10000, 0x200):
                        if body[o + 510:o + 512] == b'\x55\xaa' and body[o + 0x36:o + 0x39] == b'FAT':
                            fb = fat_bpb(body[o:o + 512])
                            e['fat_bpb_off'] = o
                            e['fat_bpb'] = fb
                            md.append('  - rsrc contains a FAT boot sector at rsrc+0x%x (partition+0x%x): OEM %r, %d B/sector, %d sec/clus, reserved %d, FATs %d, root entries %d, total %d, FATsz %d, hidden %d, label %r, type %r' % (
                                o, e['devOffset'] + o, fb['oem'], fb['bytes_per_sector'], fb['sec_per_clus'], fb['reserved'], fb['nfats'], fb['root_ent'], fb['tot16'] or fb['tot32'], fb['fatsz16'], fb['hidden'], fb['label'], fb['fstype']))
                            break
            last_end = max(e['devOffset'] + e['len'] for e in used)
            md.append('- last image ends at 0x%x = %.2f MiB -> minimum partition size %d 4K blocks; this partition: %d blocks' % (
                last_end, last_end / 1048576, (last_end + BS - 1) // BS, len(b) // BS))
            info['min_blocks'] = (last_end + BS - 1) // BS
        runs = page_runs(b)
        info['page_runs_count'] = len(runs)
        nz = sum(t - s for s, t, kk in runs if kk != 'zero')
        md.append('- non-zero 4K pages: %d of %d' % (nz // BS, len(b) // BS))
        md.append('')
        J['fw'][k] = info
    a, c = fwraw['iflash_192MiB(also written to Hitachi)'], fwraw['hitachi_pre_64MiB']
    same = 0
    while same < len(c) and a[same] == c[same]:
        same += 1
    md.append('### Old 64 MiB Hitachi partition vs iFlash partition\n')
    md.append('- identical prefix: 0x%x bytes (banner + `]ih[` header page and the zero area up to the index); first difference at 0x%x (the index)' % (same, same))
    # remnants of earlier file systems in the old fw partition
    rem = []
    for off in range(0, len(c), 0x1000):
        pg = c[off:off + 512]
        if pg[510:512] == b'\x55\xaa' and pg[3:11] in (b'BSD  4.4', b'MSDOS5.0', b'mkfs.fat'):
            f = fat_bpb(pg)
            rem.append(dict(off=hex(off), abs_4k=63 + off // BS, oem=f['oem'], label=f['label'], hidden=f['hidden'], tot32=f['tot32'], bps=f['bytes_per_sector']))
    J['fw_remnants'] = rem
    md.append('- FAT boot sectors found inside the old 64 MiB partition (stale data from earlier formatting): %s' % rem)
    for s in (b'Version 15.7.7', b'HITAPOD'):
        md.append('- string %r present: %s' % (s, s in c))
    md.append('')

    # old data partition BPB
    b = rd(P('10_hitachi/disk/data-first-1MiB.img'))
    f = fat_bpb(b[:512])
    J['old_data_bpb'] = f
    md.append('## Old Hitachi data partition (FAT32) boot sector\n')
    md.append('| field | value |')
    md.append('|---|---|')
    for kk, v in f.items():
        md.append('| %s | %s |' % (kk, v))
    bps = f['bytes_per_sector']
    fsi = b[f['fsinfo'] * bps:f['fsinfo'] * bps + 512]
    lead, struc, free, nxt = struct.unpack('<I', fsi[0:4])[0], struct.unpack('<I', fsi[484:488])[0], *struct.unpack('<II', fsi[488:496])
    md.append('\n- FSInfo @sector %d: lead 0x%08x struct 0x%08x free_count %d next_free %d' % (f['fsinfo'], lead, struc, free, nxt))
    bk = fat_bpb(b[f['bkboot'] * bps:f['bkboot'] * bps + 512])
    md.append('- backup boot sector @sector %d identical: %s' % (f['bkboot'], b[:512] == b[f['bkboot'] * bps:f['bkboot'] * bps + 512]))
    data_start = f['reserved'] + f['nfats'] * f['fatsz32']
    clusters = (f['tot32'] - data_start) // f['sec_per_clus']
    md.append('- data region starts at sector %d, cluster count %d (FAT32 needs >= 65525: %s), cluster size %d bytes' % (
        data_start, clusters, clusters >= 65525, bps * f['sec_per_clus']))
    s2 = [e for e in J['mbr']['hitachi_pre']['entries'] if e['type'] in (0x0b, 0x0c)][0]
    md.append('- hidden sectors %d == old MBR FAT32 slot start %d: %s; total %d == slot size %d: %s' % (
        f['hidden'], s2['start'], f['hidden'] == s2['start'], f['tot32'], s2['size'], f['tot32'] == s2['size']))
    md.append('- after reconstruction the FAT32 slot moved to start 49278 (size 9718241); this old boot sector (hidden=16510) no longer matches, so the data partition must have been re-created afterwards (Rockbox boots from it, so it was).')
    md.append('- offset 0x34 (qemu-ipod-classic retailOS FAT probe looks for "FAT" here or at 0x2B): %r' % b[0x34:0x37])

    with open(os.path.join(OUT, 'disk_compare.md'), 'w') as fo:
        fo.write('\n'.join(md) + '\n')
    with open(os.path.join(OUT, 'disk_compare.json'), 'w') as fo:
        json.dump(J, fo, indent=1, default=str)
    print('\n'.join(md))


if __name__ == '__main__':
    main()

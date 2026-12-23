#!/usr/bin/env python3
"""Scan RepriseOS's Ghidra SARIF exports of the Apple NOR bootloader (ONB) EFI modules.

RepriseOS ships Ghidra 12.1.4 SARIF exports of every EFI module of the 7G NOR
bootloader: ghidra/analysis/<ver>/NOR/modules/<Name>-<GUID>/*.jsonl.  They contain
NO instruction bytes (each memory section points to an external
"<module>.elf.sarif.bytes" file that is not in the repository) -- only the section
layout, function boundaries and names, defined data and resolved references.
Without any Apple binary this script
  1. compares the module layout of 2.0.1 / 2.0.4 (commit 90fec6f, the last tree that
     still carries them) with 2.0.5 (141d73af): which modules changed size;
  2. lists the function names the RepriseOS developers gave in the Ata module;
  3. lists every resolved reference from the Ata module to an ATA-controller register
     (0x38700000 + offset, names from Rockbox firmware/export/s5l87xx.h) or to another
     MMIO block, with READ/WRITE kind and the containing function.
Usage (from the investigation root):
  python3 50_analysis/onb_sarif_scan.py [REPRISEOS_CLONE] > 50_analysis/out/onb_sarif_scan.txt
Files are read with `git show <commit>:<path>` (a partial clone fetches them on demand).
"""
import collections
import json
import subprocess
import sys

REPO = sys.argv[1] if len(sys.argv) > 1 else '40_src/repriseos'
OLD = '90fec6f0f1223cf5c7707065a37362018491ce8f'  # 2026-10-09: ghidra/analysis/2.0.1, 2.0.4
NEW = '141d73af0214ff62f63ccfb330a406018dd15127'  # 2026-12-15: ghidra/analysis/2.0.5
VERSIONS = [('2.0.1', OLD), ('2.0.4', OLD), ('2.0.5', NEW)]
ATA = {0x00: 'ATA_CONTROL', 0x04: 'ATA_STATUS', 0x08: 'ATA_COMMAND', 0x0c: 'ATA_SWRST',
       0x10: 'ATA_IRQ', 0x14: 'ATA_IRQ_MASK', 0x18: 'ATA_CFG', 0x28: 'ATA_MDMA_TIME',
       0x2c: 'ATA_PIO_TIME', 0x30: 'ATA_UDMA_TIME', 0x34: 'ATA_XFR_NUM', 0x38: 'ATA_XFR_CNT',
       0x3c: 'ATA_TBUF_START', 0x40: 'ATA_TBUF_SIZE', 0x44: 'ATA_SBUF_START',
       0x48: 'ATA_SBUF_SIZE', 0x4c: 'ATA_CADR_TBUF', 0x50: 'ATA_CADR_SBUF',
       0x54: 'ATA_PIO_DTR', 0x58: 'ATA_PIO_FED', 0x5c: 'ATA_PIO_SCR', 0x60: 'ATA_PIO_LLR',
       0x64: 'ATA_PIO_LMR', 0x68: 'ATA_PIO_LHR', 0x6c: 'ATA_PIO_DVR', 0x70: 'ATA_PIO_CSD',
       0x74: 'ATA_PIO_DAD', 0x78: 'ATA_PIO_READY', 0x7c: 'ATA_PIO_RDATA',
       0x80: 'ATA_BUS_FIFO_STATUS', 0x84: 'ATA_FIFO_STATUS', 0x88: 'ATA_DMA_ADDR'}
BLOCKS = [(0x38700000, 'ATA'), (0x38a00000, 'FMC / ATA_UNKNOWN (Rockbox)'),
          (0x38b00000, 'SDCI (CE-ATA)'), (0x3cf00000, 'GPIO / PCON')]


def git(*args):
    return subprocess.run(['git', '-C', REPO, *args], check=True,
                          capture_output=True, text=True).stdout


def modules(commit, ver):
    names = git('ls-tree', '-r', '--name-only', commit,
                f'ghidra/analysis/{ver}/NOR/modules/').split()
    return sorted({n.split('/')[5] for n in names})


def jsonl(commit, ver, mod, name):
    text = git('show', f'{commit}:ghidra/analysis/{ver}/NOR/modules/{mod}/{name}')
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def addr(rec):
    a = rec['locations'][0]['physicalLocation']['address']
    return a['absoluteAddress'], a.get('length', 0)


def sections(commit, ver, mod):
    out, external = [], True
    for r in jsonl(commit, ver, mod, 'memory_map.jsonl'):
        p = r['properties']['additionalProperties']
        external &= '.sarif.bytes' in p.get('location', '')
        out.append((p['name'], *addr(r)))
    return tuple(out), external


def reg_name(v):
    if 0x38700000 <= v < 0x38700100:
        return ATA.get(v - 0x38700000, f'ATA+{v - 0x38700000:#x}')
    for base, name in BLOCKS[1:]:
        if base <= v < base + 0x100000:
            return f'{name} {v:#010x}'
    return f'{v:#010x}'


def main():
    print(f'# RepriseOS {REPO}: 2.0.1/2.0.4 @ {OLD[:10]}, 2.0.5 @ {NEW[:10]}')
    layout, ext_all = {}, True
    for ver, commit in VERSIONS:
        layout[ver] = {}
        for mod in modules(commit, ver):
            secs, ext = sections(commit, ver, mod)
            ext_all &= ext
            layout[ver][mod] = secs
        print(f'{ver}: {len(layout[ver])} modules')
    print(f'all memory sections refer to an external .sarif.bytes file (no code bytes in the repo): {ext_all}')
    for a, b in [('2.0.1', '2.0.4'), ('2.0.4', '2.0.5')]:
        same = [m.split('-')[0] for m in sorted(layout[a]) if layout[b].get(m) == layout[a][m]]
        diff = sorted((set(layout[a]) | set(layout[b])) - {m for m in layout[a] if layout[b].get(m) == layout[a][m]})
        print(f'\n## module layout {a} vs {b}: {len(same)} identical, {len(diff)} different')
        print('identical: ' + ' '.join(same))
        for m in diff:
            fa = {n: l for n, _, l in layout[a].get(m, ())}
            fb = {n: l for n, _, l in layout[b].get(m, ())}
            print(f'DIFF {m.split("-")[0]}: ' + ', '.join(
                f'{n} {fa.get(n)}->{fb.get(n)}' for n in fa if fa.get(n) != fb.get(n)))
    refsets = {}
    for ver, commit in VERSIONS:
        mod = next(m for m in layout[ver] if m.startswith('Ata-'))
        funcs = sorted((*addr(r), r['properties']['additionalProperties']['name'])
                       for r in jsonl(commit, ver, mod, 'functions.jsonl'))

        def fname(x):
            for s, n, name in funcs:
                if s <= x < s + n:
                    return f'{name}@{s:#x}' if not name.startswith('FUN_') else name
            return f'?@{x:#x}'
        named = [f'{name}@{s:#x}+{n}' for s, n, name in funcs if not name.startswith('FUN_')]
        print(f'\n## {ver} {mod}: {len(funcs)} functions; named: ' + ', '.join(named))
        print('sections: ' + ', '.join(f'{n} {l} B' for n, _, l in layout[ver][mod]))
        refs = collections.defaultdict(collections.Counter)
        rs = set()
        for r in jsonl(commit, ver, mod, 'references-analysis.jsonl'):
            p = r['properties']['additionalProperties']
            if 'to' not in p:
                continue
            v = int(p['to'], 16)
            if v < 0x30000000:
                continue
            src = addr(r)[0]
            refs[reg_name(v)][(fname(src), p.get('kind'))] += 1
            rs.add((src, v, p.get('kind')))
        refsets[ver] = rs
        for reg in sorted(refs, key=lambda k: (not k.startswith('ATA_'), k)):
            print(f'  {reg:28s} ' + '; '.join(f'{f} {k} x{c}' for (f, k), c in sorted(refs[reg].items())))
    def rw(v):
        return {x for x in refsets[v] if x[2] in ('READ', 'WRITE')}
    for a, b in [('2.0.4', '2.0.5'), ('2.0.1', '2.0.4')]:
        extra = sorted((refsets[a] ^ refsets[b]) - (rw(a) ^ rw(b)))
        print(f'\nAta MMIO references {a} vs {b}: all kinds equal: {refsets[a] == refsets[b]} '
              f'({len(refsets[a])} vs {len(refsets[b])}); READ/WRITE equal (same source addresses): '
              f'{rw(a) == rw(b)}; non-READ/WRITE differences: '
              + (', '.join(f'{s:#x}->{t:#x} {k}' for s, t, k in extra) or 'none'))


if __name__ == '__main__':
    main()

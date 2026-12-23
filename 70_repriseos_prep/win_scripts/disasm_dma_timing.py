import struct, re
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM

p = r'C:\Users\user\AppData\Roaming\com.lukasgreicius.repriseos.installer\backups\72430282000000000000000000000000\firmware\reprise.bin'
img = open(p, 'rb').read()[0x800:]
md = Cs(CS_ARCH_ARM, CS_MODE_ARM)

def dump(start, end, title):
    print(f'\n=== {title} (0x{start:06x}..0x{end:06x}) ===')
    for off in range(start, end, 4):
        word = img[off:off+4]
        insns = list(md.disasm(word, off))
        if insns:
            ins = insns[0]
            extra = ''
            if 'pc, #' in ins.op_str and ins.mnemonic == 'ldr':
                m = re.search(r'pc, #(-?0x[0-9a-f]+|-?\d+)', ins.op_str)
                if m:
                    t = (ins.address + 8 + int(m.group(1), 0)) & ~3
                    if 0 <= t <= len(img)-4:
                        val = struct.unpack_from('<I', img, t)[0]
                        extra = f'  ; [0x{t:x}]=0x{val:08x}'
            print(f'0x{off:06x}: {struct.unpack("<I", word)[0]:08x}  {ins.mnemonic:8s} {ins.op_str}{extra}')
        else:
            print(f'0x{off:06x}: {struct.unpack("<I", word)[0]:08x}  .word')

dump(0x36e094, 0x36e1e0, 'SendLBA28Cmd (0x36e094) & SendLBA48Cmd (0x36e130)')
dump(0x092424, 0x092540, 'StartDMA (0x092424)')
dump(0x07d8cc, 0x07d960, 'WaitDMA (0x07d8cc)')
dump(0x0dc0a0, 0x0dc1f0, 'SetTiming (0x0dc0a0)')
dump(0x36d858, 0x36d920, 'SendNonDataCmd (0x36d858)')

# Find real timing table: search for known Apple S5L8702 timing value 0x000191f7 or 0x02030a52 or 0x04071152 or 0x00002072 or 0x00007083
print('\n=== Search for known timing constants in reprise.bin ===')
for name, val in [('PIO_init 0x191f7', 0x191f7), ('PIO4 0x2072', 0x2072), ('PIO3 0x7083', 0x7083),
                  ('UDMA0 0x4071152', 0x4071152), ('UDMA2 0x2030a52', 0x2030a52), ('MWDMA2 0x5072', 0x5072),
                  ('0x08900914 ref', 0x08900914)]:
    pat = struct.pack('<I', val)
    hits = []
    start = 0
    while True:
        idx = img.find(pat, start)
        if idx < 0: break
        hits.append(hex(idx))
        start = idx + 1
        if len(hits) >= 8: break
    print(f'  {name}: {hits}')

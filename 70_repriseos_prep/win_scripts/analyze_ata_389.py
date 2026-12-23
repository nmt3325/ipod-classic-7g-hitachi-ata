import struct, re
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM

p = r'C:\Users\user\AppData\Roaming\com.lukasgreicius.repriseos.installer\backups\72430282000000000000000000000000\firmware\reprise.bin'
b = open(p, 'rb').read()
img = b[0x800:]

# List all 0x38900000..0x38900100 literal pool hits
hits = []
for i in range(0, len(img)-4, 4):
    v = struct.unpack_from('<I', img, i)[0]
    if 0x38900000 <= v <= 0x38900200:
        hits.append((i, v))
print(f'Total 0x38900000..0x38900200 hits: {len(hits)}')
for off, v in hits:
    print(f'  img+0x{off:06x}: 0x{v:08x}')

# Also find all occurrences of 0x38900000 via mov/orr if any, and find functions referencing those literal pools
md = Cs(CS_ARCH_ARM, CS_MODE_ARM)

# Find the exact load base address of reprise.bin (check reset vector at 0x8968)
print('\n=== Reset handler at img+0x8968 ===')
for ins in md.disasm(img[0x8968:0x89c0], 0x8968):
    extra = ''
    if 'pc, #' in ins.op_str and ins.mnemonic == 'ldr':
        m = re.search(r'pc, #(-?0x[0-9a-f]+|-?\d+)', ins.op_str)
        if m:
            t = (ins.address + 8 + int(m.group(1), 0)) & ~3
            extra = f'  ; [0x{t:x}]=0x{struct.unpack_from("<I", img, t)[0]:08x}'
    print(f'  0x{ins.address:06x}: {ins.mnemonic:8s} {ins.op_str}{extra}')

# Also check strings in 0x300000..0xa3bff8 that mention Ide / ATA / UDMA / LBA / PATA / PIO / sector
print('\n=== PATA/IDE/UDMA/4096 strings across reprise.bin ===')
for m in re.finditer(rb'[ -~]{4,80}', img):
    s = m.group(0)
    if any(k in s for k in [b'Ide1', b'Ide0', b'UDMA', b'MDMA', b'PATA', b'IORDY', b'LBA48', b'LBA28', b'ATA_', b'ata_', b'SetFeature', b'IDENTIFY', b'Identify', b'4096', b'sector size', b'SectorSize', b'BadBlock', b'bWMS']):
        print(f'  img+0x{m.start():06x}: {s.decode("ascii", "replace")}')

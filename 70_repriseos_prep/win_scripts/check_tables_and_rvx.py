import struct, re
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM

p = r'C:\Users\user\AppData\Roaming\com.lukasgreicius.repriseos.installer\backups\72430282000000000000000000000000\firmware\reprise.bin'
img = open(p, 'rb').read()[0x800:]
md = Cs(CS_ARCH_ARM, CS_MODE_ARM)

# 1. Dump timing tables around 0x90b890..0x90b960
print('=== Timing tables around 0x90b8a0..0x90b960 ===')
# Remember 0x08900914..0x0890098c is 6 tables of 5 uint32s = 0x78 bytes.
# Earlier 0x191f7 was found at 0x90b8e8, 0x7083 at 0x90b8f4 & 0x90b914, 0x5072 at 0x90b918!
# Notice 0x90b8e8 - 0x900914 = 0xafd4? Wait: let's dump 0x90b890..0x90b960 word by word!
for off in range(0x90b8a0, 0x90b960, 20):
    ws = struct.unpack_from('<5I', img, off)
    print(f'  0x{off:06x} (va~0x{0x08000000+off-0xaf98:08x}): {[hex(x) for x in ws]}')

# Find exact va-to-file offset for rodata/data by checking bWMS string ref
bwms_off = img.find(b'bWMS: failed waiting')
print('\nbWMS string file off:', hex(bwms_off))
# Find pointer to it in code around Ide1 or anywhere (search for lower 12 bits)
low12 = bwms_off & 0xfff
# Better: check 0x36dc2c..0x36e090 literal pool for 0x08xxxxxx pointers!
ptrs = []
for off in range(0x36b6bc, 0x36ea68, 4):
    w = struct.unpack_from('<I', img, off)[0]
    if 0x08000000 <= w <= 0x08b00000:
        ptrs.append((off, w))
print('0x08xxxxxx literals in Ide1:', [(hex(a), hex(v)) for a,v in ptrs[:25]])

# 2. Check SendLBA48Cmd tail (0x36e1c0..0x36e210)
print('\n=== SendLBA48Cmd tail (0x36e1c0..0x36e210) ===')
for off in range(0x36e1c0, 0x36e210, 4):
    w = img[off:off+4]
    ins = list(md.disasm(w, off))
    s = f'{ins[0].mnemonic:8s} {ins[0].op_str}' if ins else '.word'
    print(f'0x{off:06x}: {struct.unpack("<I", w)[0]:08x}  {s}')

# 3. Check callers of ATA_ReadSectors (0x36deb4) and ATA_Open (0x36dcb0) in img
print('\n=== Callers of ATA_ReadSectors (0x36deb4), ATA_Open (0x36dcb0), ATA_Init (0x36dc2c) ===')
targets = {0x36deb4: 'ATA_ReadSectors', 0x36dcb0: 'ATA_Open', 0x36dc2c: 'ATA_Init', 0x36e884: 'ATA_WriteSectors'}
for off in range(0, 0x600000, 4):
    w = struct.unpack_from('<I', img, off)[0]
    if (w & 0x0f000000) == 0x0b000000:
        imm = w & 0x00ffffff
        if imm & 0x800000: imm -= 0x1000000
        dest = (off + 8 + (imm << 2)) & 0xffffffff
        if dest in targets:
            print(f'  0x{off:06x}: bl {targets[dest]} (0x{dest:06x})')

# 4. Also check where 0x0836deb4 or 0x08362e00 or 0x36dd98 appear in RepriseOS payload area (>0x950000)
print('\n=== Search for ATA_Open_WaitNotBusy_call in reprise.bin (>0x950000) ===')
for name, val in [('0x0836dd98', 0x0836dd98), ('0x08362e00', 0x08362e00), ('0x0836dcb0', 0x0836dcb0),
                  ('0x080d7ce0', 0x080d7ce0), ('0xebf5a7d0', 0xebf5a7d0)]:
    pat = struct.pack('<I', val)
    pos = 0x950000
    hits = []
    while True:
        idx = img.find(pat, pos)
        if idx < 0: break
        hits.append(hex(idx))
        pos = idx + 1
    print(f'  {name}: {hits}')

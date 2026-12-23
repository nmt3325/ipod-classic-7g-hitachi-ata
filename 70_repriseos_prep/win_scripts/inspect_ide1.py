import struct, re
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM

p = r'C:\Users\user\AppData\Roaming\com.lukasgreicius.repriseos.installer\backups\72430282000000000000000000000000\firmware\reprise.bin'
b = open(p, 'rb').read()
img = b[0x800:]

print('=== Strings in img+0x36b000..0x370000 ===')
for m in re.finditer(rb'[ -~]{4,120}', img[0x36b000:0x370000]):
    s = m.group(0).decode('ascii', 'replace')
    if sum(c.isalpha() for c in s) >= 3:
        print(f'  0x{0x36b000+m.start():06x}: {s}')

print('\n=== MMIO literals (>=0x38000000 & <0x40000000) in img+0x36b000..0x370000 ===')
for i in range(0x36b000, 0x370000, 4):
    v = struct.unpack_from('<I', img, i)[0]
    if 0x38000000 <= v < 0x40000000:
        print(f'  0x{i:06x}: 0x{v:08x}')

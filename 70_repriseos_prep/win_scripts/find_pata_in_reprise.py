import struct
from collections import Counter

p = r'C:\Users\user\AppData\Roaming\com.lukasgreicius.repriseos.installer\backups\72430282000000000000000000000000\firmware\reprise.bin'
b = open(p, 'rb').read()
img = b[0x800:]

# Find all 0x38xxxxxx / 0x39xxxxxx / 0x3cxxxxxx / 0x3dxxxxxx peripheral base hits (top 16 bits)
bases = Counter()
by_base = {}
for i in range(0, len(img)-4, 4):
    v = struct.unpack_from('<I', img, i)[0]
    if 0x38000000 <= v <= 0x3fffffff and (v & 0xfff) < 0x200:
        base = v & 0xffff0000
        bases[base] += 1
        by_base.setdefault(base, []).append((i, v))

for base, cnt in bases.most_common(30):
    sample = [(hex(i), hex(v)) for i, v in by_base[base][:6]]
    print(f'0x{base:08x}: {cnt:4d} hits  sample={sample}')

import struct, re
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM

p = r'C:\Users\user\AppData\Roaming\com.lukasgreicius.repriseos.installer\backups\72430282000000000000000000000000\firmware\reprise.bin'
b = open(p, 'rb').read()
img = b[0x800:]

md = Cs(CS_ARCH_ARM, CS_MODE_ARM)

# First determine load base from entry code at img[0:0x100]
print('=== Entry at img+0 ===')
for ins in md.disasm(img[:0x80], 0):
    print(f'0x{ins.address:06x}: {ins.mnemonic:8s} {ins.op_str}')
print('Literals 0x40..0x80:', [hex(x) for x in struct.unpack_from('<16I', img, 0x40)])

# Check strings in img[0x0db000:0x0e8000]
print('\n=== Strings in img 0x0db000..0x0e8000 ===')
for m in re.finditer(rb'[ -~]{5,120}', img[0x0db000:0x0e8000]):
    s = m.group(0).decode('ascii', 'replace')
    if sum(c.isalpha() for c in s) >= 4:
        print(f'  img+0x{0x0db000+m.start():06x}: {s}')

# Disassemble around img+0x004c00..0x005000 (first 0x38e00000 cluster)
print('\n=== Disasm cluster 1: img 0x004c80..0x004f40 ===')
for ins in md.disasm(img[0x004c80:0x004f40], 0x004c80):
    extra = ''
    if 'pc, #' in ins.op_str and ins.mnemonic == 'ldr':
        m = re.search(r'pc, #(-?0x[0-9a-f]+|-?\d+)', ins.op_str)
        if m:
            off = int(m.group(1), 0)
            target = (ins.address + 8 + off) & ~3
            if 0 <= target <= len(img)-4:
                val = struct.unpack_from('<I', img, target)[0]
                extra = f'  ; [0x{target:x}] = 0x{val:08x}'
    print(f'0x{ins.address:06x}: {ins.mnemonic:8s} {ins.op_str}{extra}')

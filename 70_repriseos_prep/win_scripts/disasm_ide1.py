import struct, re
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM

p = r'C:\Users\user\AppData\Roaming\com.lukasgreicius.repriseos.installer\backups\72430282000000000000000000000000\firmware\reprise.bin'
b = open(p, 'rb').read()
img = b[0x800:]

# Find ALL 0x38700000 hits in img
hits = [i for i in range(0, len(img)-4, 4) if 0x38700000 <= struct.unpack_from('<I', img, i)[0] <= 0x38700200]
print('All 0x38700000 hits:', [hex(x) for x in hits])

# Disassemble img+0x36d680..0x36ec00 to a local file and print function boundaries & key ops
md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
out = []
for ins in md.disasm(img[0x36d680:0x36f100], 0x36d680):
    extra = ''
    if 'pc, #' in ins.op_str and ins.mnemonic == 'ldr':
        m = re.search(r'pc, #(-?0x[0-9a-f]+|-?\d+)', ins.op_str)
        if m:
            t = (ins.address + 8 + int(m.group(1), 0)) & ~3
            if 0 <= t <= len(img)-4:
                val = struct.unpack_from('<I', img, t)[0]
                extra = f'  ; [0x{t:x}]=0x{val:08x}'
    out.append(f'0x{ins.address:06x}: {ins.bytes.hex()}  {ins.mnemonic:8s} {ins.op_str}{extra}')
open(r'C:\Users\user\RepriseOS-Prep\ide1_disasm.txt', 'w').write('\n'.join(out))
print('Wrote', len(out), 'lines to ide1_disasm.txt')
# Print function entries (push {..., lr})
for line in out:
    if 'push' in line and 'lr' in line:
        print('FUNC:', line)

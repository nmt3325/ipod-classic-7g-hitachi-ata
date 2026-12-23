import struct, re
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM

p = r'C:\Users\user\AppData\Roaming\com.lukasgreicius.repriseos.installer\backups\72430282000000000000000000000000\firmware\reprise.bin'
b = open(p, 'rb').read()
img = b[0x800:]
md = Cs(CS_ARCH_ARM, CS_MODE_ARM)

# Check IMG1 header load/entry and section layout
print('IMG1 magic:', b[:4], 'ver:', b[4:8], 'fmt:', b[8], 'entrypoint:', hex(struct.unpack_from('<I', b, 0xc)[0]),
      'bodyLen:', hex(struct.unpack_from('<I', b, 0x10)[0]))
# Check reset vector / init code at img[0..0x100]
for off in range(0, 0x80, 4):
    w = struct.unpack_from('<I', img, off)[0]
    insns = list(md.disasm(img[off:off+4], off))
    s = f'{insns[0].mnemonic:8s} {insns[0].op_str}' if insns else '.word'
    print(f'0x{off:04x}: {w:08x}  {s}')

# Disasm 0x0b1c54 and 0x36e884..0x36ea68 (WriteSectors) and 0x912a8..0x91320 (BuildTaskFile)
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

dump(0x0b1c54, 0x0b1cb0, '0x0b1c54 (CheckDriveReady?)')
dump(0x0912a8, 0x091340, '0x0912a8 (BuildLBA28) & 0x0912d8 (BuildLBA48)')
dump(0x36e884, 0x36ea68, '0x36e884 (ATA_WriteSectors)')

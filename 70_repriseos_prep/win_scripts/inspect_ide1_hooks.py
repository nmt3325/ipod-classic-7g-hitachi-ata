import struct, re
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM

p = r'C:\Users\user\AppData\Roaming\com.lukasgreicius.repriseos.installer\backups\72430282000000000000000000000000\firmware\reprise.bin'
b = open(p, 'rb').read()
img = b[0x800:]
md = Cs(CS_ARCH_ARM, CS_MODE_ARM)

# Find ALL branches in 0x36c000..0x36f500 targeting >= 0xa00000 (RepriseOS hooks!)
print('=== Branches from 0x36b000..0x36f500 into >= 0xa00000 ===')
for off in range(0x36b000, 0x36f500, 4):
    w = struct.unpack_from('<I', img, off)[0]
    op = (w >> 24) & 0x0f
    if op in (0x0a, 0x0b): # b / bl
        imm = w & 0x00ffffff
        if imm & 0x800000:
            imm -= 0x1000000
        target = off + 8 + (imm << 2)
        if target >= 0x9e0000 or target < 0x10000:
            ins = next(md.disasm(img[off:off+4], off))
            print(f'  0x{off:06x}: {ins.mnemonic:6s} 0x{target:06x}')

# Also print the disassembly of functions around 0x36d7a0..0x36e300 (IdeInit, WaitBusy, IdentifyAta, etc.)
print('\n=== Disasm 0x36d7a0..0x36dc88 (first half of Ide1) ===')
for off in range(0x36d7a0, 0x36dc88, 4):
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

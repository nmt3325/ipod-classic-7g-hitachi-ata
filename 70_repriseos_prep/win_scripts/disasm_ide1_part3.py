import struct, re
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM

p = r'C:\Users\user\AppData\Roaming\com.lukasgreicius.repriseos.installer\backups\72430282000000000000000000000000\firmware\reprise.bin'
b = open(p, 'rb').read()
img = b[0x800:]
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

dump(0x36d6c0, 0x36d7a0, '0x36d6c0 & 0x36d730 (ATA_Open post-Identify cmds)')
dump(0x36e688, 0x36e884, '0x36e688..0x36e884 (SetFeatures / WaitIrq)')
dump(0x90508, 0x90538, '0x90508 (highest_bit)')
dump(0xbb77c, 0xbb7c0, '0xbb77c (ATA_ReadRegister)')
dump(0xc4c58, 0xc4d40, '0xc4c58 (ReadPioData) & 0xc4d0c (ATA_WriteRegister)')

print('\n=== Timing tables at 0x900914..0x90098c ===')
for idx, base in enumerate(range(0x900914, 0x90098c, 0x14)):
    vals = struct.unpack_from('<5I', img, base)
    print(f'  table[{idx}] @ 0x{base:06x}: {[hex(v) for v in vals]}')

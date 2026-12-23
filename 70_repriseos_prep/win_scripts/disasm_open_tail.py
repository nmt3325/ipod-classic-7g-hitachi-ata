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

# 1. ATA_Open full tail (0x36dd80..0x36de44) and caller (0x36d7a0..0x36d858)
dump(0x36d7a0, 0x36d858, '0x36d7a0 (Caller of ATA_Open)')
dump(0x36dd80, 0x36de44, '0x36dd80..0x36de44 (ATA_Open second half)')

# 2. Check function pointers to ATA_ReadSectors (VA 0x0836deb4 - 0xaf98 = 0x08362f1c) and ATA_WriteSectors (VA 0x083638ec)
for name, file_off in [('ATA_ReadSectors', 0x36deb4), ('ATA_WriteSectors', 0x36e884),
                       ('ATA_Open', 0x36dcb0), ('ATA_Init', 0x36dc2c), ('IdentifyAta', 0x36da18)]:
    va = 0x08000000 + file_off - 0xaf98
    pat = struct.pack('<I', va)
    hits = []
    pos = 0
    while True:
        idx = img.find(pat, pos)
        if idx < 0: break
        hits.append(hex(idx))
        pos = idx + 1
    print(f'VA {hex(va)} ({name}) refs in img: {hits}')

# 3. Check 0x36c050..0x36c130 (where 0x1000 and 0x200 were found)
dump(0x36c050, 0x36c130, '0x36c050..0x36c130 (Block size / sector logic)')

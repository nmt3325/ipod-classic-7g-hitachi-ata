import struct, re
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM

p = r'C:\Users\user\AppData\Roaming\com.lukasgreicius.repriseos.installer\backups\72430282000000000000000000000000\firmware\reprise.bin'
img = open(p, 'rb').read()[0x800:]
md = Cs(CS_ARCH_ARM, CS_MODE_ARM)

def dump(start, end, title):
    print(f'\n=== {title} (img+0x{start:06x}..0x{end:06x}) ===')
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

dump(0x36dc2c, 0x36dcb0, 'ATA_Init (0x36dc2c)')
dump(0x36da18, 0x36dc28, 'IdentifyAta (0x36da18)')
dump(0x36e84c, 0x36e884, 'WaitIrq (0x36e84c)')
dump(0x0c4c58, 0x0c4d0c, 'ReadPioData (0x0c4c58)')
dump(0x0b1c54, 0x0b1cb0, 'CheckDriveReady (0x0b1c54)')

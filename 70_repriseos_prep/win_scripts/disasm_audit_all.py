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

dump(0x36d938, 0x36da18, 'CheckError (0x36d938) & 0x36d9c8 (ATA_Init helper)')
dump(0x36e688, 0x36e730, 'SetFeatures (0x36e688) & SmartEnable (0x36e6f8)')
dump(0x0d7d30, 0x0d7d74, 'ATA_WaitNotBusy loop tail (0x0d7d30..0x0d7d74)')
dump(0x0bb77c, 0x0bb7c0, 'ATA_ReadRegister (0x0bb77c)')

# Find ALL callers of ATA_WaitNotBusy (0x0d7ce0) across the entire binary
print('\n=== ALL callers of ATA_WaitNotBusy (0x0d7ce0) ===')
for off in range(0, 0x600000, 4):
    w = struct.unpack_from('<I', img, off)[0]
    if (w & 0x0f000000) == 0x0b000000:
        imm = w & 0x00ffffff
        if imm & 0x800000: imm -= 0x1000000
        dest = (off + 8 + (imm << 2)) & 0xffffffff
        if dest == 0x0d7ce0:
            print(f'  file 0x{off:06x} (VA 0x{0x08000000+off-0xaf98:08x}): bl 0x0d7ce0')

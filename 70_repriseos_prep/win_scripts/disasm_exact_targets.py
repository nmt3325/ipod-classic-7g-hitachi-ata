import struct, re
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM

p = r'C:\Users\user\AppData\Roaming\com.lukasgreicius.repriseos.installer\backups\72430282000000000000000000000000\firmware\reprise.bin'
raw = open(p, 'rb').read()
print('reprise.bin total size:', len(raw), hex(len(raw)))
print('IMG1 header first 64 bytes:', raw[:64].hex())
print('IMG1 magic:', raw[:4], 'version:', raw[4:7], 'format:', raw[7])
hdr = struct.unpack_from('<IIIIIIII', raw, 8)
print('IMG1 fields (entrypoint, body_len, data_len, footer_cert_off, footer_cert_len, salt, ...):', [hex(x) for x in hdr])

img = raw[0x800:]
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

dump(0x0d7ce0, 0x0d7d54, 'ATA_WaitNotBusy (0x0d7ce0)')
dump(0x0ce244, 0x0ce398, 'SetTransferMode (0x0ce244)')
dump(0x36deb4, 0x36e090, 'ATA_ReadSectors (0x36deb4)')

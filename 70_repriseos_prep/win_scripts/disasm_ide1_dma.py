import struct, re
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM

p = r'C:\Users\user\AppData\Roaming\com.lukasgreicius.repriseos.installer\backups\72430282000000000000000000000000\firmware\reprise.bin'
b = open(p, 'rb').read()
img = b[0x800:]
md = Cs(CS_ARCH_ARM, CS_MODE_ARM)

def dump_fn(start, max_insns, title):
    print(f'\n=== {title} @ 0x{start:06x} ===')
    for k in range(max_insns):
        off = start + k*4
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
            if ins.mnemonic == 'pop' and 'pc' in ins.op_str and k > 5:
                # check if next is literal pool or another push
                nxt = struct.unpack_from('<I', img, off+4)[0]
                if (nxt & 0xffff0000) == 0xe92d0000:
                    break
        else:
            print(f'0x{off:06x}: {struct.unpack("<I", word)[0]:08x}  .word')

dump_fn(0xce244, 90, 'SetTransferMode (0xce244)')
dump_fn(0x92424, 90, 'StartDMA (0x92424)')
dump_fn(0x7d8cc, 70, 'WaitDMA (0x7d8cc)')
dump_fn(0xdc0a0, 90, 'SetTiming (0xdc0a0)')
dump_fn(0xd7ce0, 60, 'WaitNotBusy (0xd7ce0)')

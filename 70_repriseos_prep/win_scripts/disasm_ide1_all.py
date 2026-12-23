import struct, re
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM

p = r'C:\Users\user\AppData\Roaming\com.lukasgreicius.repriseos.installer\backups\72430282000000000000000000000000\firmware\reprise.bin'
b = open(p, 'rb').read()
img = b[0x800:]
md = Cs(CS_ARCH_ARM, CS_MODE_ARM)

def disasm_range(start, end, outfile):
    lines = []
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
            lines.append(f'0x{off:06x}: {struct.unpack("<I", word)[0]:08x}  {ins.mnemonic:8s} {ins.op_str}{extra}')
        else:
            lines.append(f'0x{off:06x}: {struct.unpack("<I", word)[0]:08x}  .word')
    open(outfile, 'w').write('\n'.join(lines))
    return lines

l1 = disasm_range(0x36d680, 0x36f000, r'C:\Users\user\RepriseOS-Prep\ide1_full.txt')
print('ide1_full.txt lines:', len(l1))
# Print where hooks / branches to >0x9e0000 exist inside Ide1!
for ln in l1:
    if ('0x9' in ln or '0xa' in ln) and ('b ' in ln or 'bl ' in ln or 'ldr' in ln):
        print('  HOOK?', ln)
# Print all functions in ide1_full
for ln in l1:
    if 'push' in ln and 'lr' in ln:
        print('  FUNC:', ln)

# Also inspect 0x9e3900..0x9e3b00 and 0xa20000..0xa3bff8 strings
print('\n=== Strings in 0xa20000..0xa3bff8 (RepriseOS injected payload) ===')
for m in re.finditer(rb'[ -~]{5,100}', img[0xa20000:]):
    s = m.group(0).decode('ascii', 'replace')
    if any(k in s.lower() for k in ['ata', 'ide', 'disk', 'stor', 'reprise', 'rvx', 'ext', 'fat', '4096', '512', 'udma', 'pio', 'err', 'fail', 'boot']):
        print(f'  0x{0xa20000+m.start():06x}: {s}')

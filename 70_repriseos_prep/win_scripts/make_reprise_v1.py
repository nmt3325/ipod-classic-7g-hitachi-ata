import struct, hashlib
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM

src = r'C:\Users\user\AppData\Roaming\com.lukasgreicius.repriseos.installer\backups\72430282000000000000000000000000\firmware\reprise.bin'
dst = r'C:\Users\user\RepriseOS-Prep\reprise_v1.bin'

raw = bytearray(open(src, 'rb').read())
HDR = 0x800
md = Cs(CS_ARCH_ARM, CS_MODE_ARM)

def write_u32(img_off, val, expect_old):
    foff = HDR + img_off
    cur = struct.unpack_from('<I', raw, foff)[0]
    assert cur == expect_old, f'Mismatch at img+0x{img_off:x}: got 0x{cur:08x}, expected 0x{expect_old:08x}'
    struct.pack_into('<I', raw, foff, val)

def encode_b(from_off, to_off, cond=0xe, link=False):
    diff = to_off - (from_off + 8)
    assert diff % 4 == 0
    imm24 = (diff >> 2) & 0x00ffffff
    op = 0x0b000000 if link else 0x0a000000
    return (cond << 28) | op | imm24

# Patch 1: ATA_WaitNotBusy (img+0x0d7d0c..0x0d7d20)
# Wait for (status & 0xC0) == 0x40 (BSY==0 && DRDY==1) BEFORE checking ERR (bit 0).
# Original:
#   0x0d7d0c: e3100001  tst   r0, #1
#   0x0d7d10: 13a00002  movne r0, #2
#   0x0d7d14: 1a000005  bne   #0xd7d30
#   0x0d7d18: e3100080  tst   r0, #0x80
#   0x0d7d1c: 1a000004  bne   #0xd7d34
#   0x0d7d20: e59d0000  ldr   r0, [sp]
write_u32(0x0d7d0c, 0xe20010c0, 0xe3100001)                         # and   r1, r0, #0xc0
write_u32(0x0d7d10, 0xe3510040, 0x13a00002)                         # cmp   r1, #0x40
write_u32(0x0d7d14, encode_b(0x0d7d14, 0x0d7d34, cond=1), 0x1a000005) # bne   #0xd7d34
write_u32(0x0d7d18, 0xe3100001, 0xe3100080)                         # tst   r0, #1
write_u32(0x0d7d1c, 0x13a00002, 0x1a000004)                         # movne r0, #2
write_u32(0x0d7d20, encode_b(0x0d7d20, 0x0d7d30, cond=1), 0xe59d0000) # bne   #0xd7d30

# Patch 2: CheckError (img+0x36d940..0x36d964)
# Remove unused AltStatus read and require BSY==0 && ERR==1 ((status & 0x81) == 1) before reporting error.
# Original:
#   0x36d940: e28d1004  add   r1, sp, #4
#   0x36d944: e2840020  add   r0, r4, #0x20
#   0x36d948: ebf5378b  bl    #0xbb77c
#   0x36d94c: e1a0100d  mov   r1, sp
#   0x36d950: e284001c  add   r0, r4, #0x1c
#   0x36d954: ebf53788  bl    #0xbb77c
#   0x36d958: e59d0000  ldr   r0, [sp]
#   0x36d95c: e3100001  tst   r0, #1
#   0x36d960: 03a00000  moveq r0, #0
#   0x36d964: 0a00000f  beq   #0x36d9a8
write_u32(0x36d940, 0xe1a0100d, 0xe28d1004)                                     # mov   r1, sp
write_u32(0x36d944, 0xe284001c, 0xe2840020)                                     # add   r0, r4, #0x1c
write_u32(0x36d948, encode_b(0x36d948, 0x0bb77c, cond=0xe, link=True), 0xebf5378b) # bl #0xbb77c
write_u32(0x36d94c, 0xe59d0000, 0xe1a0100d)                                     # ldr   r0, [sp]
write_u32(0x36d950, 0xe2000081, 0xe284001c)                                     # and   r0, r0, #0x81
write_u32(0x36d954, 0xe3500001, 0xebf53788)                                     # cmp   r0, #1
write_u32(0x36d958, 0x13a00000, 0xe59d0000)                                     # movne r0, #0
write_u32(0x36d95c, encode_b(0x36d95c, 0x36d9a8, cond=1), 0xe3100001)           # bne   #0x36d9a8
write_u32(0x36d960, 0xe1a00000, 0x03a00000)                                     # nop
write_u32(0x36d964, 0xe1a00000, 0x0a00000f)                                     # nop

# Patch 3: IdentifyAta out-of-bounds buf[0x200] checksum bug (img+0x36dae4)
# Preserve 0x36dae0: mov r1, r5; skip buggy buf[0x200]==0xa5 checksum check by branching to 0x36db14.
# Original:
#   0x36dad8: e3a02c02  mov   r2, #0x200
#   0x36dadc: e19220b5  ldrh  r2, [r2, r5]
#   0x36dae0: e1a01005  mov   r1, r5
#   0x36dae4: e20220ff  and   r2, r2, #0xff
write_u32(0x36dad8, 0xe1a00000, 0xe3a02c02)                                     # nop (don't read OOB buf[0x200])
write_u32(0x36dadc, 0xe1a00000, 0xe19220b5)                                     # nop
write_u32(0x36dae4, encode_b(0x36dae4, 0x36db14, cond=0xe), 0xe20220ff)         # b     #0x36db14

open(dst, 'wb').write(raw)
print('Wrote:', dst, 'size:', len(raw))
print('SHA256 orig:', hashlib.sha256(open(src,'rb').read()).hexdigest())
print('SHA256   v1:', hashlib.sha256(raw).hexdigest())

# Verify by disassembling all 3 patched regions
img = raw[HDR:]
for title, s, e in [
    ('Patched ATA_WaitNotBusy', 0x0d7d00, 0x0d7d40),
    ('Patched CheckError',      0x36d938, 0x36d970),
    ('Patched IdentifyAta OOB', 0x36dad0, 0x36db20),
]:
    print(f'\n=== {title} ===')
    for off in range(s, e, 4):
        w = img[off:off+4]
        ins = list(md.disasm(w, off))[0]
        print(f'0x{off:06x}: {struct.unpack("<I", w)[0]:08x}  {ins.mnemonic:8s} {ins.op_str}')

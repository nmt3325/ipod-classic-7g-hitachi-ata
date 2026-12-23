import struct
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM

p = r'C:\Users\user\AppData\Roaming\com.lukasgreicius.repriseos.installer\backups\72430282000000000000000000000000\firmware\reprise.bin'
b = open(p, 'rb').read()
img = b[0x800:]
md = Cs(CS_ARCH_ARM, CS_MODE_ARM)

# Check where 0x08900914 timing table actually lives by searching for known Apple S5L8702 PIO/UDMA timing constants
# Also check reset handler at 0x8968!
print('=== Reset handler @ 0x8968 ===')
for off in range(0x8968, 0x8a40, 4):
    w = struct.unpack_from('<I', img, off)[0]
    insns = list(md.disasm(img[off:off+4], off))
    s = f'{insns[0].mnemonic:8s} {insns[0].op_str}' if insns else '.word'
    print(f'0x{off:06x}: {w:08x}  {s}')

# Check entrypoint 0xa3bff8 and nearby
print('\n=== Tail around 0xa3bf80..len ===')
print('len(img):', hex(len(img)), 'len(b):', hex(len(b)))
for off in range(len(img)-0x40, len(img), 4):
    w = struct.unpack_from('<I', img, off)[0]
    print(f'0x{off:06x}: {w:08x}')

# Find actual virtual-to-file offset by checking string references or 0x089d8aa4 / 0x08900914
# Look for bWMS string reference
bwms = img.find(b'bWMS: failed waiting')
print('\nbWMS file offset:', hex(bwms))
# Search for pointer to 0x08000000 + bwms or similar
for delta in range(-0x20000, 0x20000, 4):
    addr = 0x08000000 + bwms + delta
    if delta == 0:
        pass
# Better: search for 0x08900914 - 0x08000000 with various deltas or check .rodata copy in 0x8968
# Also find all occurrences of 0xdf6c36b1 (RV_SITE_ATA_Open_WaitNotBusy_call hash!) in img!
h = struct.pack('<I', 0xdf6c36b1)
pos = img.find(h)
print('RV_SITE_ATA_Open_WaitNotBusy_call hash @', hex(pos) if pos >= 0 else None)
if pos >= 0:
    vals = struct.unpack_from('<7I', img, pos)
    print('  site_table entry in reprise.bin:', [hex(x) for x in vals])

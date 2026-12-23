import struct, re, importlib.util, shutil

p = r'C:\Users\user\AppData\Roaming\com.lukasgreicius.repriseos.installer\backups\72430282000000000000000000000000\firmware\reprise.bin'
b = open(p, 'rb').read()
print('capstone:', importlib.util.find_spec('capstone') is not None)
print('objdump:', shutil.which('objdump'), 'llvm-objdump:', shutil.which('llvm-objdump'), 'arm-none-eabi-objdump:', shutil.which('arm-none-eabi-objdump'))
print('size:', len(b))
print('Header words:', [hex(x) for x in struct.unpack_from('<16I', b, 0)])

# Check 4-byte aligned occurrences of 0x38000000 (ATA base)
pat = struct.pack('<I', 0x38000000)
aligned = [i for i in range(0, len(b)-4, 4) if b[i:i+4] == pat]
print('4-byte aligned 0x38000000:', len(aligned), [hex(x) for x in aligned[:30]])

# Check ATA register constants like 0x38000028, 0x38000004, 0x3800000c, 0x38000030, 0x38000054, etc.
for reg in [0x38000000, 0x38000004, 0x38000008, 0x3800000c, 0x38000028, 0x38000030, 0x38000054, 0x38000074]:
    pat = struct.pack('<I', reg)
    hits = [i for i in range(0, len(b)-4, 4) if b[i:i+4] == pat]
    if hits:
        print(f'reg 0x{reg:08x}: {len(hits)} hits -> {[hex(x) for x in hits[:15]]}')

print('=== Strings in 0x060000..0x120000 ===')
for m in re.finditer(rb'[ -~]{5,120}', b[0x60000:0x120000]):
    s = m.group(0)
    if any(k in s for k in [b'Ide1', b'bWMS', b'ATA', b'UDMA', b'DMA', b'PIO', b'IORDY', b'LBA', b'ident', b'Ident', b'IDENT', b'sector', b'Sector', b'4096', b'HDD', b'Hdd', b'CE-ATA', b'disk', b'Disk', b'Busy', b'BUSY', b'DRQ', b'Reset', b'reset', b'Timing', b'timing', b'Feature', b'feature']):
        off = 0x60000 + m.start()
        print(f'0x{off:06x}: {s.decode("ascii", "replace")}')

import ctypes, struct

# 1. Read-only test of \\.\PhysicalDrive1 LBA 0 and LBA 49278
GENERIC_READ = 0x80000000
FILE_SHARE_READ = 1
FILE_SHARE_WRITE = 2
OPEN_EXISTING = 3
h = ctypes.windll.kernel32.CreateFileW(r'\\.\PhysicalDrive1', GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, None, OPEN_EXISTING, 0, None)
print('CreateFileW handle:', h, 'lastErr:', ctypes.windll.kernel32.GetLastError())
if h != -1 and h != 0xffffffffffffffff:
    for lba in [0, 63, 49278]:
        off = ctypes.c_longlong(lba * 4096)
        ok_seek = ctypes.windll.kernel32.SetFilePointerEx(h, off, None, 0)
        buf = ctypes.create_string_buffer(4096)
        nread = ctypes.c_ulong(0)
        ok_read = ctypes.windll.kernel32.ReadFile(h, buf, 4096, ctypes.byref(nread), None)
        err = ctypes.windll.kernel32.GetLastError()
        raw = buf.raw[:nread.value]
        print(f'LBA {lba} (byte 0x{lba*4096:x}): ok={ok_read} nread={nread.value} err={err}')
        if nread.value >= 512:
            print('  head 32B:', raw[:32].hex())
            if lba == 0:
                print('  MBR part entries (0x1be..0x1fe):', raw[0x1be:0x1fe].hex())
                print('  sig (0x1fe..0x200):', raw[0x1fe:0x200].hex())
    ctypes.windll.kernel32.CloseHandle(h)

# 2. Check timing table in reprise.bin by inspecting 0x3a28 startup / relocation
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
p = r'C:\Users\user\AppData\Roaming\com.lukasgreicius.repriseos.installer\backups\72430282000000000000000000000000\firmware\reprise.bin'
img = open(p, 'rb').read()[0x800:]
md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
print('\n=== Startup @ 0x3a28 ===')
for off in range(0x3a28, 0x3aa0, 4):
    w = struct.unpack_from('<I', img, off)[0]
    insns = list(md.disasm(img[off:off+4], off))
    s = f'{insns[0].mnemonic:8s} {insns[0].op_str}' if insns else '.word'
    print(f'0x{off:06x}: {w:08x}  {s}')

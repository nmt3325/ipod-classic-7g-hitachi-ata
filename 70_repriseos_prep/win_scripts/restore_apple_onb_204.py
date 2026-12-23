#!/usr/bin/env python3
"""
Restore stock Apple 2.0.4 ONB (0x1f800 bytes, enc_type=2 plaintext IM3 signed with
device HWKEYAES_UKEY keyidx=2) to NOR 0x8000..0x27FFF via emCORE USB monitor.

Safety guarantees:
  - Default mode is --dry-run (NO writes to device; can run fully offline with --offline-test).
  - Never touches NOR 0x0000..0x7FFF (SysCfg). Saves full 1 MiB NOR backup before writing.
  - Verifies Apple 2.0.4 ONB SHA-1 prefix (0685df28e4d7f482c073b05326fcb0fe) and EFI _FVH checksum.
  - Signs header[16:32] and header[64:80] via device HWKEYAES_UKEY (keyidx=2) and verifies by
    immediately decrypting both back on-device before any NOR write.
  - After writing 0x8000..0x27FFF, reads back 0x0000..0x27FFF and asserts:
      1) SysCfg 0x0000..0x7FFF is byte-for-byte identical to pre-write backup
      2) NOR 0x8000..0x27FFF matches the written 128 KiB IM3 image SHA-256
"""
import argparse
import hashlib
import os
import struct
import sys
import time

DEFAULT_AUPD_DEC = r"C:\Users\user\.desktop-mcp\win-db17bba8\work\emcore-env\ipsw_tmp\aupd_dec.bin"
DEFAULT_EMCORE_TOOLS = r"C:\Users\user\.desktop-mcp\win-db17bba8\work\emcore-env\tools-v1"
APPLE_204_ONB_OFFSET = 0x24428
APPLE_LOADER_BYTES = 0x1F800
APPLE_204_ONB_SHA1_16 = bytes.fromhex("0685df28e4d7f482c073b05326fcb0fe")
NOR_SYSCFG_SIZE = 0x8000
NOR_BOOT_OFFSET = 0x8000
NOR_BOOT_TOTAL = 0x20000  # 0x800 IM3 header + 0x1f800 Apple ONB
NOR_TOTAL_SIZE = 0x100000
HWKEYAES_UKEY = 2


def validate_apple_onb_volume(plain: bytes) -> None:
    if len(plain) != APPLE_LOADER_BYTES:
        raise ValueError(f"Expected {APPLE_LOADER_BYTES:#x} bytes, got {len(plain):#x}")
    reset_insn = struct.unpack_from("<I", plain, 0)[0]
    if (reset_insn & 0xFF000000) != 0xEA000000:
        raise ValueError(f"Invalid ARM reset branch: {reset_insn:#010x}")
    vol = plain[0x100:]
    if vol[40:44] != b"_FVH":
        raise ValueError("Missing _FVH signature at +0x128")
    fv_len = struct.unpack_from("<Q", vol, 32)[0]
    if fv_len != len(vol):
        raise ValueError(f"EFI volume length mismatch: {fv_len:#x} vs {len(vol):#x}")
    hdr_sz = struct.unpack_from("<H", vol, 48)[0]
    if hdr_sz < 0x48 or hdr_sz > len(vol) or (hdr_sz % 8) != 0:
        raise ValueError(f"Invalid EFI volume header size: {hdr_sz:#x}")
    csum = sum(struct.unpack_from(f"<{hdr_sz // 2}H", vol, 0)) & 0xFFFF
    if csum != 0:
        raise ValueError(f"EFI volume header checksum mismatch: {csum:#06x}")


def load_apple_204_onb(aupd_path: str) -> bytes:
    with open(aupd_path, "rb") as f:
        data = f.read()
    onb = data[APPLE_204_ONB_OFFSET : APPLE_204_ONB_OFFSET + APPLE_LOADER_BYTES]
    validate_apple_onb_volume(onb)
    h16 = hashlib.sha1(onb).digest()[:16]
    if h16 != APPLE_204_ONB_SHA1_16:
        raise ValueError(
            f"Apple 2.0.4 ONB SHA-1[:16] mismatch: {h16.hex()} != {APPLE_204_ONB_SHA1_16.hex()}"
        )
    return onb


def build_plaintext_im3(onb: bytes, encrypt_ukey_16b) -> bytes:
    """Build 0x20000-byte enc_type=2 IM3 (0x800 header + 0x1f800 plaintext ONB)."""
    hdr = bytearray(0x800)
    hdr[0:7] = b"87021.0"
    hdr[7] = 2  # enc_type=2: plaintext body, UKEY-signed data_sign & info_sign
    struct.pack_into("<I", hdr, 8, 0)  # entrypoint = 0
    struct.pack_into("<I", hdr, 12, len(onb))  # data_sz = 0x1f800
    body_sha1_16 = hashlib.sha1(onb).digest()[:16]
    hdr[16:32] = encrypt_ukey_16b(body_sha1_16)
    info_sha1_16 = hashlib.sha1(bytes(hdr[0:64])).digest()[:16]
    hdr[64:80] = encrypt_ukey_16b(info_sha1_16)
    img = bytes(hdr) + onb
    assert len(img) == NOR_BOOT_TOTAL
    return img


def main() -> int:
    ap = argparse.ArgumentParser(description="Restore stock Apple 2.0.4 ONB to NOR 0x8000 via emCORE")
    ap.add_argument("--aupd", default=DEFAULT_AUPD_DEC, help="Path to decrypted aupd_dec.bin")
    ap.add_argument("--tools-dir", default=DEFAULT_EMCORE_TOOLS, help="Path to emcore tools-v1")
    ap.add_argument("--backup-dir", default=os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument("--offline-test", action="store_true", help="Run offline unit self-test without USB device")
    ap.add_argument("--write", action="store_true", help="Actually write NOR 0x8000..0x27FFF (default is dry-run)")
    args = ap.parse_args()

    onb = load_apple_204_onb(args.aupd)
    print(f"[OK] Loaded & verified Apple 2.0.4 ONB ({len(onb)} bytes, sha1[:16]={APPLE_204_ONB_SHA1_16.hex()})")

    if args.offline_test:
        # Identity mock for UKEY to verify IM3 header layout & RepriseOS bootloader.rs verification logic
        img = build_plaintext_im3(onb, lambda b: b)
        hdr, body = img[:0x800], img[0x800:]
        assert hdr[:8] == b"87021.0\x02"
        assert struct.unpack_from("<I", hdr, 8)[0] == 0
        assert struct.unpack_from("<I", hdr, 12)[0] == APPLE_LOADER_BYTES
        assert hdr[16:32] == hashlib.sha1(body).digest()[:16]
        assert hdr[64:80] == hashlib.sha1(hdr[:64]).digest()[:16]
        validate_apple_onb_volume(body)
        print(f"[OK] Offline self-test PASSED: IM3 total={len(img):#x} bytes, sha256={hashlib.sha256(img).hexdigest()}")
        return 0

    import usb.core
    import libusb_package
    _b = libusb_package.get_libusb1_backend()
    _orig = usb.core.find
    usb.core.find = lambda *a, **kw: _orig(*a, **{**kw, "backend": kw.get("backend") or _b})
    sys.path.insert(0, args.tools_dir)
    import libemcore

    e = libemcore.Emcore()
    print("[OK] Connected to emCORE USB monitor")

    # 1. Read full 1 MiB NOR backup
    nor_buf = e.memalign(0x1000, NOR_TOTAL_SIZE)
    try:
        e.bootflashread(nor_buf, 0, NOR_TOTAL_SIZE)
        nor_before = bytearray()
        for off in range(0, NOR_TOTAL_SIZE, 65536):
            nor_before.extend(e.read(nor_buf + off, 65536))
    finally:
        e.free(nor_buf)

    nor_before = bytes(nor_before)
    syscfg_before = nor_before[:NOR_SYSCFG_SIZE]
    if syscfg_before[:4] != b"gCyS" and syscfg_before[:4] != b"SCfg":
        print(f"[WARN] NOR[0:4] = {syscfg_before[:4]!r} (checking SysCfg magic)")
    syscfg_sha = hashlib.sha256(syscfg_before).hexdigest()
    ts = time.strftime("%Y%m%d_%H%M%S")
    bak_path = os.path.join(args.backup_dir, f"nor_backup_before_apple_onb_{ts}.bin")
    with open(bak_path, "wb") as f:
        f.write(nor_before)
    print(f"[OK] Saved 1 MiB NOR backup: {bak_path}")
    print(f"     SysCfg (0x0000..0x7FFF) sha256 = {syscfg_sha}")
    print(f"     Current NOR[0x8000:0x8010]     = {nor_before[0x8000:0x8010].hex()}")

    # 2. Sign IM3 using device HWKEYAES_UKEY (keyidx=2) and immediately decrypt to verify
    def ukey_encrypt_16b(block16: bytes) -> bytes:
        assert len(block16) == 16
        b = e.memalign(0x1000, 0x1000)
        try:
            e.write(b, block16)
            e.aesencrypt(b, 16, HWKEYAES_UKEY)
            ct = bytes(e.read(b, 16))
            # Verify round-trip decrypt on device
            e.aesdecrypt(b, 16, HWKEYAES_UKEY)
            pt = bytes(e.read(b, 16))
            if pt != block16:
                raise RuntimeError(f"UKEY round-trip mismatch: {pt.hex()} != {block16.hex()}")
            return ct
        finally:
            e.free(b)

    im3 = build_plaintext_im3(onb, ukey_encrypt_16b)
    im3_sha = hashlib.sha256(im3).hexdigest()
    print(f"[OK] Built & UKEY-verified Apple 2.0.4 ONB IM3 ({len(im3)} bytes, sha256={im3_sha})")

    if not args.write:
        print("[DRY-RUN] Not writing NOR. Re-run with --write to flash NOR 0x8000..0x27FFF.")
        return 0

    # 3. Write NOR 0x8000..0x27FFF (128 KiB) ONLY
    wbuf = e.memalign(0x1000, NOR_BOOT_TOTAL)
    try:
        for off in range(0, NOR_BOOT_TOTAL, 65536):
            e.write(wbuf + off, im3[off : off + 65536])
        print("[..] Flashing NOR 0x8000..0x27FFF (SysCfg 0x0000..0x7FFF untouched)...")
        e.bootflashwrite(wbuf, NOR_BOOT_OFFSET, NOR_BOOT_TOTAL)
    finally:
        e.free(wbuf)

    # 4. Read back 0x0000..0x27FFF and verify both SysCfg preservation and IM3 exact match
    rbuf = e.memalign(0x1000, NOR_SYSCFG_SIZE + NOR_BOOT_TOTAL)
    try:
        e.bootflashread(rbuf, 0, NOR_SYSCFG_SIZE + NOR_BOOT_TOTAL)
        rb = bytearray()
        for off in range(0, NOR_SYSCFG_SIZE + NOR_BOOT_TOTAL, 32768):
            sz = min(32768, NOR_SYSCFG_SIZE + NOR_BOOT_TOTAL - off)
            rb.extend(e.read(rbuf + off, sz))
    finally:
        e.free(rbuf)

    syscfg_after = bytes(rb[:NOR_SYSCFG_SIZE])
    im3_after = bytes(rb[NOR_BOOT_OFFSET : NOR_BOOT_OFFSET + NOR_BOOT_TOTAL])
    if syscfg_after != syscfg_before:
        raise RuntimeError("CRITICAL: SysCfg changed during NOR write!")
    if im3_after != im3:
        raise RuntimeError(
            f"NOR readback mismatch! expected={im3_sha} got={hashlib.sha256(im3_after).hexdigest()}"
        )
    print("[SUCCESS] NOR 0x8000..0x27FFF verified == stock Apple 2.0.4 ONB (enc_type=2, UKEY-signed).")
    print("[SUCCESS] SysCfg 0x0000..0x7FFF verified 100% UNCHANGED.")
    print("[NEXT] Put iPod into DFU mode (MENU+SELECT 12s) and run repriseos-installer_windows_x64.exe!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

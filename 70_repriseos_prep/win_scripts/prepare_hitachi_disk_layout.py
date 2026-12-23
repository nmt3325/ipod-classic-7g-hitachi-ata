#!/usr/bin/env python3
"""
Prepare Apple 7G-compatible disk layout (4096-byte logical/physical sectors) on
Hitachi 40GB HDD (HTC368040H5CE00, 9,767,520 sectors of 4096 bytes) WITHOUT iTunes:
  - LBA 0:            Apple 7G MBR (byte-identical to reconstructed-first-block.img)
                        slot0: type=0x0c (FAT32 LBA), start=49278, count=9718241 (~37.07 GiB)
                        slot1: type=0x3f (Apple FW),  start=63,    count=49152   (192.0 MiB)
  - LBA 63..49214:    Firmware-38.9.0.5 extracted from iPod_38.2.0.5.ipsw (Apple 2.0.5 rsrc/osos)
  - LBA 49278..end:   Clean 4096-byte/sector FAT32 filesystem passing all 17 checks of
                      RepriseOS usb-helper/layout.c::file_layout_ok().

Safety guarantees:
  - Default mode is --offline-test / --dry-run (NO writes to any real disk or device).
  - Supports writing via emCORE USB monitor (storage_write_sectors_md) with strict drive-size check
    (9,767,520 sectors x 4096 B) and explicit --write-emcore --confirm-wipe-hitachi-40gb flags.
"""
import argparse
import hashlib
import os
import struct
import sys
import zipfile

EXPECTED_SECTORS_4K = 9767520
SECTOR_SIZE = 4096
FW_START_LBA = 63
FW_COUNT_LBA = 49152       # 192 MiB at 4096 B/sector
DATA_START_LBA = 49278
DATA_COUNT_LBA = 9718241   # 49278 + 9718241 = 9767519 < 9767520
RECON_MBR_SHA256 = "ed188804e61cda9c363c6881afefa6e139c320841cc01cfbeea6d164de983fe5"
DEFAULT_IPSW = r"C:\Users\user\RepriseOS-Prep\iPod_38.2.0.5.ipsw"
DEFAULT_EMCORE_TOOLS = r"C:\Users\user\.desktop-mcp\win-db17bba8\work\emcore-env\tools-v1"


def build_hitachi_mbr() -> bytes:
    """Exact 4096-byte MBR matching 10_hitachi/disk/reconstructed-first-block.img."""
    mbr = bytearray(SECTOR_SIZE)
    mbr[446:512] = bytes.fromhex(
        "80110d030cfeffff7ec00000e1499400"
        "000101003f100c033f00000000c00000"
        "00000000000000000000000000000000"
        "00000000000000000000000000000000"
        "55aa"
    )
    digest = hashlib.sha256(mbr).hexdigest()
    assert digest == RECON_MBR_SHA256, f"MBR sha256 mismatch: {digest}"
    return bytes(mbr)


def build_fat32_metadata_4k(total_sectors_4k: int, volume_label: bytes = b"IPOD       "):
    """
    Build minimal clean 4096-byte/sector FAT32 metadata regions for DATA partition:
      - bytes_per_sector = 4096
      - sectors_per_cluster = 8 (32 KiB clusters -> ~1.21M clusters, comfortably in [65525, 0x0ffffff5))
      - reserved_sectors = 32
      - num_fats = 2
      - fat_size_sectors = ceil((clusters + 2) * 4 / 4096)
    Returns dict of relative-LBA -> bytes (all multiples of 4096 B).
    """
    bps = 4096
    spc = 8
    reserved = 32
    num_fats = 2

    # Compute FAT size iteratively
    fat_sz = 1
    for _ in range(8):
        data_secs = total_sectors_4k - reserved - num_fats * fat_sz
        clusters = data_secs // spc
        needed = ((clusters + 2) * 4 + bps - 1) // bps
        if needed == fat_sz:
            break
        fat_sz = needed
    data_secs = total_sectors_4k - reserved - num_fats * fat_sz
    clusters = data_secs // spc
    assert 65525 <= clusters < 0x0FFFFFF5
    assert (fat_sz * bps // 4) >= (clusters + 2)

    # VBR (sector 0)
    vbr = bytearray(bps)
    vbr[0:3] = b"\xEB\x58\x90"
    vbr[3:11] = b"MSDOS5.0"
    struct.pack_into("<H", vbr, 11, bps)
    vbr[13] = spc
    struct.pack_into("<H", vbr, 14, reserved)
    vbr[16] = num_fats
    struct.pack_into("<H", vbr, 17, 0)         # root entries = 0 (FAT32)
    struct.pack_into("<H", vbr, 19, 0)         # total16 = 0
    vbr[21] = 0xF8                             # media
    struct.pack_into("<H", vbr, 22, 0)         # fat16 = 0
    struct.pack_into("<H", vbr, 24, 63)        # spt
    struct.pack_into("<H", vbr, 26, 255)       # heads
    struct.pack_into("<I", vbr, 28, DATA_START_LBA)
    struct.pack_into("<I", vbr, 32, total_sectors_4k)
    struct.pack_into("<I", vbr, 36, fat_sz)
    struct.pack_into("<H", vbr, 40, 0)         # ext flags
    struct.pack_into("<H", vbr, 42, 0)         # fs version = 0
    struct.pack_into("<I", vbr, 44, 2)         # root cluster = 2
    struct.pack_into("<H", vbr, 48, 1)         # fsinfo sector = 1
    struct.pack_into("<H", vbr, 50, 6)         # backup boot sector = 6
    vbr[64] = 0x80
    vbr[66] = 0x29
    struct.pack_into("<I", vbr, 67, 0x20261222)
    vbr[71:82] = (volume_label + b" " * 11)[:11]
    vbr[82:90] = b"FAT32   "
    vbr[510:512] = b"\x55\xAA"

    # FSInfo (sector 1)
    fsi = bytearray(bps)
    struct.pack_into("<I", fsi, 0, 0x41615252)
    struct.pack_into("<I", fsi, 484, 0x61417272)
    struct.pack_into("<I", fsi, 488, clusters - 1)  # free clusters
    struct.pack_into("<I", fsi, 492, 3)             # next free cluster
    fsi[510:512] = b"\x55\xAA"

    # FAT initial sector (cluster 0, 1, 2=EOF)
    fat0 = bytearray(bps)
    struct.pack_into("<III", fat0, 0, 0x0FFFFFF8, 0x0FFFFFFF, 0x0FFFFFFF)

    # Empty root directory cluster (8 sectors of zeros)
    root_cluster = bytes(spc * bps)

    return {
        "reserved": reserved,
        "fat_sz": fat_sz,
        "clusters": clusters,
        "spc": spc,
        "vbr": bytes(vbr),
        "fsi": bytes(fsi),
        "fat0": bytes(fat0),
        "root_cluster": root_cluster,
    }


def verify_reprise_file_layout_ok(mbr: bytes, vbr: bytes, total_512_sectors: int) -> None:
    """Exact Python mirror of RepriseOS usb-helper/layout.c::file_layout_ok()."""
    scale = 8  # 4096 B / 512 B
    found = 0
    start = end = 0
    for i in range(4):
        p = mbr[446 + i * 16 : 446 + (i + 1) * 16]
        if p[4] not in (0x0B, 0x0C):
            continue
        found += 1
        assert found == 1, "LAYOUT_MULTIPLE_FAT32"
        bps = struct.unpack_from("<H", vbr, 11)[0]
        assert 512 <= bps <= 4096 and (bps & (bps - 1)) == 0, "LAYOUT_SECTOR_SIZE"
        start = struct.unpack_from("<I", p, 8)[0] * scale
        end = start + struct.unpack_from("<I", p, 12)[0] * scale
        reserved = struct.unpack_from("<H", vbr, 14)[0]
        sectors = struct.unpack_from("<I", vbr, 32)[0]
        fat = struct.unpack_from("<I", vbr, 36)[0]
        overhead = reserved + vbr[16] * fat
        cluster = vbr[13]
        assert start and end > start and end <= total_512_sectors, "LAYOUT_PARTITION_BOUNDS"
        assert cluster and (cluster & (cluster - 1)) == 0, "LAYOUT_CLUSTER_SIZE"
        assert reserved > 0, "LAYOUT_RESERVED_SECTORS"
        assert 1 <= vbr[16] <= 2, "LAYOUT_FAT_COUNT"
        assert fat > 0, "LAYOUT_FAT_SIZE"
        assert sectors * (bps // 512) <= (end - start), "LAYOUT_VOLUME_BOUNDS"
        assert overhead < sectors, "LAYOUT_DATA_REGION"
        assert vbr[17] == 0 and vbr[18] == 0, "LAYOUT_ROOT_ENTRIES"
        assert vbr[19] == 0 and vbr[20] == 0, "LAYOUT_FAT16_VOLUME"
        assert vbr[22] == 0 and vbr[23] == 0, "LAYOUT_FAT16_SIZE"
        assert vbr[42] == 0 and vbr[43] == 0, "LAYOUT_FAT_VERSION"
        assert vbr[510] == 0x55 and vbr[511] == 0xAA, "LAYOUT_FAT_SIGNATURE"
        clusters = (sectors - overhead) // cluster
        assert 65525 <= clusters < 0x0FFFFFF5, "LAYOUT_CLUSTER_COUNT"
        assert (fat * bps // 4) >= clusters + 2, "LAYOUT_FAT_CAPACITY"
        root_cl = struct.unpack_from("<I", vbr, 44)[0]
        assert 2 <= root_cl < clusters + 2, "LAYOUT_ROOT_CLUSTER"
    assert found == 1, "LAYOUT_NO_FAT32"
    for i in range(4):
        p = mbr[446 + i * 16 : 446 + (i + 1) * 16]
        cnt = struct.unpack_from("<I", p, 12)[0]
        if not cnt or p[4] in (0x0B, 0x0C):
            continue
        first = struct.unpack_from("<I", p, 8)[0] * scale
        last = first + cnt * scale
        assert first > 0 and last <= total_512_sectors, "LAYOUT_OTHER_PARTITION_BOUNDS"
        assert not (first < end and last > start), "LAYOUT_PARTITION_OVERLAP"


def main() -> int:
    ap = argparse.ArgumentParser(description="Prepare Apple 7G 192MiB+FAT32 layout on Hitachi 40GB HDD")
    ap.add_argument("--ipsw", default=DEFAULT_IPSW, help="Path to iPod_38.2.0.5.ipsw")
    ap.add_argument("--tools-dir", default=DEFAULT_EMCORE_TOOLS, help="Path to emcore tools-v1")
    ap.add_argument("--offline-test", action="store_true", help="Offline validation without touching device")
    ap.add_argument("--write-emcore", action="store_true", help="Write layout to Hitachi HDD via emCORE")
    ap.add_argument("--confirm-wipe-hitachi-40gb", action="store_true", help="Required confirmation to wipe HDD")
    args = ap.parse_args()

    mbr = build_hitachi_mbr()
    fat = build_fat32_metadata_4k(DATA_COUNT_LBA)
    verify_reprise_file_layout_ok(mbr, fat["vbr"], EXPECTED_SECTORS_4K * 8)
    print(f"[OK] MBR sha256={hashlib.sha256(mbr).hexdigest()} (matches reconstructed-first-block.img)")
    print(
        f"[OK] FAT32 (4096B/sec): reserved={fat['reserved']}, fat_sz={fat['fat_sz']} secs x2, "
        f"clusters={fat['clusters']} (32 KiB/cluster)"
    )
    print("[OK] Verified all 17 RepriseOS usb-helper/layout.c::file_layout_ok() checks PASSED!")

    if args.offline_test:
        if os.path.isfile(args.ipsw):
            with zipfile.ZipFile(args.ipsw) as z:
                fw_info = z.getinfo("Firmware-38.9.0.5")
                print(
                    f"[OK] Found Firmware-38.9.0.5 in IPSW: {fw_info.file_size} bytes "
                    f"({fw_info.file_size // 4096} sectors <= {FW_COUNT_LBA} slots)"
                )
                assert fw_info.file_size % 4096 == 0
                assert fw_info.file_size // 4096 <= FW_COUNT_LBA
        else:
            print(f"[INFO] IPSW not yet at {args.ipsw} (will be required before --write-emcore)")
        return 0

    if not (args.write_emcore and args.confirm_wipe_hitachi_40gb):
        print("[DRY-RUN] Pass both --write-emcore and --confirm-wipe-hitachi-40gb to write HDD.")
        return 0

    if not os.path.isfile(args.ipsw):
        raise FileNotFoundError(f"Missing IPSW: {args.ipsw}")
    with zipfile.ZipFile(args.ipsw) as z:
        fw_bytes = z.read("Firmware-38.9.0.5")
    assert len(fw_bytes) % SECTOR_SIZE == 0 and (len(fw_bytes) // SECTOR_SIZE) <= FW_COUNT_LBA

    import usb.core
    import libusb_package
    _b = libusb_package.get_libusb1_backend()
    _orig = usb.core.find
    usb.core.find = lambda *a, **kw: _orig(*a, **{**kw, "backend": kw.get("backend") or _b})
    sys.path.insert(0, args.tools_dir)
    import libemcore

    e = libemcore.Emcore()
    info = e.storage_get_info(0)
    print(f"[OK] Connected to emCORE storage(0): {info}")
    if info["numsectors"] != EXPECTED_SECTORS_4K or info["sectorsize"] != SECTOR_SIZE:
        raise RuntimeError(
            f"Safety abort: expected {EXPECTED_SECTORS_4K} x {SECTOR_SIZE}B (Hitachi 40GB), "
            f"got {info["numsectors"]} x {info["sectorsize"]}B"
        )

    CHUNK_SECS = 256  # 1 MiB per transfer
    buf = e.memalign(0x1000, CHUNK_SECS * SECTOR_SIZE)
    try:
        def write_lba(lba: int, data: bytes):
            assert len(data) % SECTOR_SIZE == 0
            total_s = len(data) // SECTOR_SIZE
            pos = 0
            while pos < total_s:
                n = min(CHUNK_SECS, total_s - pos)
                chunk = data[pos * SECTOR_SIZE : (pos + n) * SECTOR_SIZE]
                for off in range(0, len(chunk), 65536):
                    e.write(buf + off, chunk[off : off + 65536])
                e.storage_write_sectors_md(0, lba + pos, n, buf)
                if pos and (pos % 2560 == 0): print(f"  wrote {pos}/{total_s} sectors ({pos*4//1024} MiB)...", flush=True)
                pos += n

        print("[1/4] Writing Apple 7G MBR to LBA 0...")
        write_lba(0, mbr)

        print(f"[2/4] Writing Firmware-38.9.0.5 ({len(fw_bytes)//1048576} MiB) to LBA {FW_START_LBA}...")
        write_lba(FW_START_LBA, fw_bytes)

        print(f"[3/4] Writing clean 4K-sector FAT32 metadata at LBA {DATA_START_LBA}...")
        # Reserved sectors (0..31): VBR at 0, FSInfo at 1, Backup VBR at 6, Backup FSInfo at 7
        res_blob = bytearray(fat["reserved"] * SECTOR_SIZE)
        res_blob[0 : SECTOR_SIZE] = fat["vbr"]
        res_blob[SECTOR_SIZE : 2 * SECTOR_SIZE] = fat["fsi"]
        res_blob[6 * SECTOR_SIZE : 7 * SECTOR_SIZE] = fat["vbr"]
        res_blob[7 * SECTOR_SIZE : 8 * SECTOR_SIZE] = fat["fsi"]
        write_lba(DATA_START_LBA, bytes(res_blob))

        # Zero both FAT tables and write initial cluster 0/1/2 markers
        zero_chunk = bytes(CHUNK_SECS * SECTOR_SIZE)
        for fat_idx in range(2):
            fat_base = DATA_START_LBA + fat["reserved"] + fat_idx * fat["fat_sz"]
            write_lba(fat_base, fat["fat0"])
            rem = fat["fat_sz"] - 1
            cur = fat_base + 1
            while rem > 0:
                n = min(CHUNK_SECS, rem)
                write_lba(cur, zero_chunk[: n * SECTOR_SIZE])
                cur += n
                rem -= n

        # Zero root directory cluster (cluster 2)
        data_base = DATA_START_LBA + fat["reserved"] + 2 * fat["fat_sz"]
        write_lba(data_base, fat["root_cluster"])

        print("[4/4] Reading back LBA 0 and VBR to verify...")
        e.storage_read_sectors_md(0, 0, 1, buf)
        rb_mbr = bytes(e.read(buf, SECTOR_SIZE))
        e.storage_read_sectors_md(0, DATA_START_LBA, 1, buf)
        rb_vbr = bytes(e.read(buf, SECTOR_SIZE))
        assert rb_mbr == mbr, "MBR readback mismatch!"
        assert rb_vbr == fat["vbr"], "VBR readback mismatch!"
        verify_reprise_file_layout_ok(rb_mbr, rb_vbr, EXPECTED_SECTORS_4K * 8)
    finally:
        e.free(buf)

    print("[SUCCESS] Hitachi 40GB HDD now has Apple 7G 192MiB Firmware + clean FAT32 layout!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())



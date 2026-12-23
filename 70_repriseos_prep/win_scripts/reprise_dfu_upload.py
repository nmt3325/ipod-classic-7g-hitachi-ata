#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""
Standalone Windows/cross-platform Python port of RepriseOS `reprise-device`
DFU -> Upload Helper -> Bulk Stream -> DFU Return -> Watchdog Restart tool.

Used for installing custom/patched RepriseOS firmware (such as `reprise_v1.bin`
with the Hitachi HTC426020G5CE00 PIO/DMA fix) onto an iPod Classic 7G in
BootROM DFU mode (05ac:1223) without needing the Rust GUI installer.

Supports:
  - Both libusb (pyusb + libusb_package) and native Windows Apple DFU driver
    (\\PIPE0 over SetupAPI GUID {b8085869-feb9-404b-8cb1-1e5c14fa8c54}) for DFU
  - Full BootROM fingerprint + 64 KiB dump (or verified cache)
  - S5L8702 cold-init relocation into the RepriseOS v3 upload helper image
  - Bulk WinUSB upload helper transport (f055:180d, interface 0xff/0x52/0x02)
  - Storage diagnostics (0x56), ATA probe (0x57), read attempts (0x58)
  - Storage inspection mode (mode=2) and single/batch file upload with SHA-256
    verification on device + nonce-verified DFU return record at 0x2201f000 +
    status cross-check at 0x2201fa80
  - Optional Rockbox piezo tones + watchdog restart into the installed firmware
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import hashlib
import json
import os
import secrets
import struct
import sys
import time
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

# ---------------------------------------------------------------------------
# Protocol & Hardware Constants (matching reprise-device)
# ---------------------------------------------------------------------------

APPLE_VID = 0x05AC
CLASSIC_DFU_PID = 0x1223
BOOTROM_SIZE = 0x10000

PREFIX_SIZE = 0x220284A8 - 0x22028220  # 0x288 (648 bytes)

FAST_ROM_WINDOWS = (
    (0x400, 0x80),
    (0x4800, 0x100),
    (0xA500, 0x200),
    (0xA8C0, 0x200),
)
FAST_ROM_WINDOWS_SHA256 = (
    "275b874cadb2ab1476e1851b1850438771faf95f7210b11fa2cce4ab2e167fcf"
)
SUPPORTED_BOOTROM_SHA256 = (
    "69c087afc5753d7f0f11f09b141b372af753a854bc526673ea444c486d6003e4"
)

# Upload helper constants (upload/protocol.rs & upload/image.rs)
RESULT_ADDR = 0x2201FA80
RESULT_SIZE = 320
RETURN_RECORD_ADDR = 0x2201F000
STORAGE_RESULT_ADDR = 0x2201FBC0

REQ_STATUS = 0x52
REQ_START = 0x53
REQ_ACKNOWLEDGE = 0x54
REQ_CANCEL = 0x55
REQ_DIAGNOSTICS = 0x56
REQ_PROBE = 0x57
REQ_ATTEMPT = 0x58
REQ_NEXT = 0x59

DIAGNOSTICS_SIZE = 312
PROBE_SIZE = 96
ATTEMPT_SIZE = 1056

CONFIG_SIZE = 248
COLD_INIT_SIZE = 1024
COLD_INIT_TAG = b"\xfe\xff\xff\xeaREPRISE-ROM\x00"
NONCE_TAG = b"REPRISE-NONCE-01"
UPLOAD_TAG = b"REPRISE-UPLOAD2\x00"
ROM_START = 0xC0
ROM_END = 0x284

STATE_READY = 1
STATE_VERIFYING = 3
STATE_COMPLETE = 4

MORE_FILES = 4
BATCH_FILES = 64
MAX_UPLOAD_SIZE = 0x7FFF_FFFF
CHUNK_SIZE = 65536


class RepriseError(RuntimeError):
    """Generic protocol or device error."""


class UsbError(RepriseError):
    """USB transport error with normalized category."""

    def __init__(self, operation: str, kind: str, detail: str):
        super().__init__(f"USB {operation} ({kind}): {detail}")
        self.operation = operation
        self.kind = kind  # "timeout", "no_device", "pipe", "io", "access", "not_supported", "not_found", "other"
        self.detail = detail


def _u32(buf: bytes | bytearray, off: int) -> int:
    return struct.unpack_from("<I", buf, off)[0]


def _i32(buf: bytes | bytearray, off: int) -> int:
    return struct.unpack_from("<i", buf, off)[0]


def _u64(buf: bytes | bytearray, off: int) -> int:
    return struct.unpack_from("<Q", buf, off)[0]


def _exact(label: str, got: int, expected: int) -> None:
    if got != expected:
        raise RepriseError(f"{label}: expected {expected} bytes, got {got}")


def image_crc(data: bytes) -> int:
    """
    S5L8702 DFU image CRC-32 (matching dfu.rs::image_crc).
    Note: starts at 0xFFFFFFFF and does NOT apply the final bitwise NOT!
    """
    return (zlib.crc32(data) ^ 0xFFFFFFFF) & 0xFFFFFFFF


# ---------------------------------------------------------------------------
# ARM Mini-Assembler & Payloads (1:1 port of payload.rs)
# ---------------------------------------------------------------------------


class Arm:
    """Deduplicates literals in encounter order to match wInd3x / payload.rs."""

    def __init__(self) -> None:
        self.code: list[int] = []
        self.literals: list[tuple[int, int]] = []

    def literal(self, register: int, value: int) -> None:
        self.literals.append((len(self.code), value & 0xFFFFFFFF))
        self.code.append(0xE59F0000 | ((register & 0xF) << 12))

    def value(self, register: int, value: int) -> None:
        value &= 0xFFFFFFFF
        if value < 256:
            self.code.append(0xE3A00000 | ((register & 0xF) << 12) | value)
        else:
            self.literal(register, value)

    def branch_to(self, instruction: int, target: int) -> None:
        displacement = target - instruction - 2
        self.code[instruction] |= displacement & 0x00FFFFFF

    def call(self, address: int, arguments: tuple[int, ...] = ()) -> None:
        assert len(arguments) <= 4
        for reg, val in enumerate(arguments):
            self.value(reg, val)
        self.literal(14, address)
        self.code.append(0xE12FFF3E)  # blx lr

    def aes_call(self, address: int, arguments: tuple[int, ...] = ()) -> None:
        assert len(arguments) <= 5
        if len(arguments) == 5:
            self.code.append(0xE24DD008)  # sub sp, sp, #8
            self.literal(0, arguments[4])
            self.code.append(0xE58D0000)  # str r0, [sp]
        for reg, val in enumerate(arguments[:4]):
            self.literal(reg, val)
        self.literal(14, address)
        self.code.append(0xE12FFF3E)
        if len(arguments) == 5:
            self.code.append(0xE28DD008)

    def footer(self, address: int) -> None:
        self.literal(0, address)
        self.value(1, 64)
        self.literal(2, 0x2000AA40)
        self.code.append(0xE12FFF32)  # blx r2
        self.literal(14, 0x200048D4)
        self.code.append(0xE12FFF1E)  # bx lr

    def fast_footer(self, address: int, response_size: int) -> None:
        self.aes_call(0x20000468, ())
        self.aes_call(0x2000A514, ())
        self.aes_call(0x2000AA40, (address, response_size))
        self.code.extend([0xE59D4000, 0xE59DE004, 0xE28DD008, 0xE12FFF1E])

    def finish(self) -> bytes:
        code_len = len(self.code)
        pool: list[int] = []
        for instr_idx, val in self.literals:
            try:
                pool_idx = pool.index(val)
            except ValueError:
                pool.append(val)
                pool_idx = len(pool) - 1
            offset = (code_len + pool_idx) * 4 - (instr_idx * 4 + 8)
            assert 0 <= offset < 4096, f"literal pool offset out of range: {offset}"
            self.code[instr_idx] |= offset
        words = self.code + pool
        out = struct.pack(f"<{len(words)}I", *words)
        assert PREFIX_SIZE + len(out) <= 0x400, f"payload too large: {PREFIX_SIZE + len(out)}"
        return out


def payload_fast_aes_key(size: int, decrypt: bool, key: int = 1) -> bytes:
    if key not in (1, 2):
        raise RepriseError("Unsupported hardware AES key")
    if not (16 <= size <= 512) or (size % 16 != 0):
        raise RepriseError("AES chunk must be 16..512 bytes, aligned to 16")
    buf = 0x22028220
    arm = Arm()
    arm.call(0x20000418)
    if decrypt:
        arm.aes_call(0x2000147C, (10,))
        arm.aes_call(0x20000474, ())
        arm.aes_call(0x20001F04, (buf + 16, size, key, 0, buf + 16 + size))
        arm.literal(1, 0x38C0000C)
        arm.literal(2, 100000)
        poll = len(arm.code)
        arm.code.extend([0xE5910000, 0xE200000F, 0xE3500000])
        complete_branch = len(arm.code)
        arm.code.append(0x1A000000)
        arm.code.extend([0xE2422001, 0xE3520000])
        poll_branch = len(arm.code)
        arm.code.append(0x1A000000)
        arm.branch_to(poll_branch, poll)
        arm.aes_call(0x20001AFC, ())
        arm.code.append(0xE3A02001)
        return_branch = len(arm.code)
        arm.code.append(0xEA000000)
        arm.branch_to(complete_branch, len(arm.code))
        arm.aes_call(0x20001D48, ())
        arm.code.append(0xE3A02000)
        arm.branch_to(return_branch, len(arm.code))
        arm.aes_call(0x20000454, ())
    else:
        arm.code.append(0xE3A02000)
    arm.literal(1, buf)
    arm.code.append(0xE5812000)
    arm.fast_footer(buf, size + 16)
    return arm.finish()


def payload_fast_aes(size: int, decrypt: bool) -> bytes:
    return payload_fast_aes_key(size, decrypt, 1)


def payload_memory_read(address: int) -> bytes:
    arm = Arm()
    arm.call(0x20000418)
    arm.footer(address)
    return arm.finish()


def payload_fast_bootrom(offset: int) -> bytes:
    if offset > 0xFE00 or (offset % 512 != 0):
        raise RepriseError("Fast BootROM offset must be 512-byte aligned within 64 KiB")
    arm = Arm()
    arm.call(0x20000418)
    arm.fast_footer(0x20000000 + offset, 512)
    return arm.finish()


def payload_fast_memory(address: int, size: int) -> bytes:
    if not (1 <= size <= 512) or (address + size > (1 << 32)):
        raise RepriseError("Invalid memory reply range")
    arm = Arm()
    arm.call(0x20000418)
    arm.fast_footer(address, size)
    return arm.finish()


def payload_image_hook() -> bytes:
    a = Arm()
    a.call(0x20000418)
    a.literal(0, 0x2203FFF8)
    a.code.append(0xE5900000)
    a.literal(1, 379)
    a.code.append(0xE0800001)
    descriptor_ref = len(a.literals)
    a.literal(1, 0)
    a.code.append(0xE5D12000)
    copy = len(a.code)
    a.code.extend(
        [0xE5D13000, 0xE5C03000, 0xE2811001, 0xE2800001, 0xE2422001, 0xE3520000]
    )
    branch = len(a.code)
    a.code.append(0x1A000000)
    a.branch_to(branch, copy)
    skip = len(a.code)
    a.code.append(0xEA000000)
    hook = len(a.code)
    a.code.extend([0xE24DD004, 0xE58DE000])
    a.literal(4, 0x2203FFF8)
    a.code.extend([0xE5941000, 0xE5910738, 0xE590002C])
    a.literal(1, 0x800)
    a.code.append(0xE0811000)
    a.literal(2, 0x20000AC4)
    a.code.append(0xE12FFF32)
    a.literal(0, 0x2203FFF8)
    a.code.extend([0xE5900000, 0xE3A01001, 0xE580102C])
    a.literal(1, 0x302E31)
    a.code.extend(
        [
            0xE5801034,
            0xE3A01000,
            0xE5801030,
            0xE59DE000,
            0xE28DD004,
            0xE3A00000,
            0xE12FFF1E,
        ]
    )
    a.branch_to(skip, len(a.code))
    a.literal(0, 0x2203D800)
    a.literal(1, 0x220284A8 + hook * 4)
    a.literal(2, 0x100)
    copy = len(a.code)
    a.code.extend(
        [0xE5D13000, 0xE5C03000, 0xE2811001, 0xE2800001, 0xE2422001, 0xE3520000]
    )
    branch = len(a.code)
    a.code.append(0x1A000000)
    a.branch_to(branch, copy)
    a.literal(0, 0x2203FFF8)
    a.code.append(0xE5900000)
    a.literal(1, 0x2203D800)
    a.code.append(0xE5801028)
    a.footer(0x20000000)
    instr_idx, _ = a.literals[descriptor_ref]
    a.literals[descriptor_ref] = (instr_idx, 0x220284A8 + len(a.code) * 4)
    desc = bytes([20, 3]) + "haxed dfu".encode("utf-16-le")
    assert len(desc) == 20
    a.code.extend(struct.unpack("<5I", desc))
    return a.finish()


def payload_restart() -> bytes:
    arm = Arm()
    arm.literal(4, 0x3C500000)
    arm.code.extend(
        [
            0xE5941044,
            0xE3C11C01,
            0xE5841044,
            0xE5941010,
            0xE1A01801,
            0xE1A01821,
            0xE5841010,
            0xE594104C,
            0xE3C11020,
            0xE584104C,
        ]
    )
    arm.literal(5, 0x3C7000A0)
    arm.literal(1, 0x440)
    arm.code.extend(
        [
            0xE5851000,
            0xE3A0100B,
            0xE5851010,
            0xE3E01000,
            0xE5851008,
            0xE3A01003,
            0xE5851004,
        ]
    )
    arm.literal(6, 0x3CF00200)
    arm.literal(7, 0x60E)
    for period, duration in ((1000, 100_000), (500, 150_000)):
        arm.literal(0, duration)
        arm.code.extend([0xE5951014, 0xE0810000])
        arm.value(2, period // 2)
        tone = len(arm.code)
        arm.code.extend([0xE2277001, 0xE5867000, 0xE5953014, 0xE0833002])
        delay = len(arm.code)
        arm.code.extend([0xE5951014, 0xE0511003, 0x4A000000])
        arm.branch_to(len(arm.code) - 1, delay)
        arm.code.extend([0xE5951014, 0xE0511000, 0x4A000000])
        arm.branch_to(len(arm.code) - 1, tone)
    arm.code.extend([0xE3C77001, 0xE5867000])
    arm.literal(0, 0x3C800000)
    arm.literal(1, 0x100000)
    arm.code.extend([0xE5801000, 0xEAFFFFFE])
    return arm.finish()


# ---------------------------------------------------------------------------
# Upload Helper Image, Cold-Init Relocation & Wire Protocol
# ---------------------------------------------------------------------------


def validate_destination(path: str) -> None:
    if (
        len(path) < 2
        or len(path) >= 192
        or not path.startswith("/")
        or path.lower().startswith("/.reprise-")
    ):
        raise RepriseError(
            f"Destination must be an absolute ASCII path under 192 bytes: {path!r}"
        )
    raw = path.encode("ascii", errors="strict")
    forbidden = b'\\:*?"<>|'
    if any(not (32 <= b <= 126) or b in forbidden for b in raw):
        raise RepriseError(f"Destination contains invalid characters: {path!r}")
    for comp in path[1:].split("/"):
        if not comp or comp in (".", "..") or comp.endswith((".", " ")):
            raise RepriseError(f"Destination has invalid path component: {path!r}")


def more_files(index: int, count: int) -> bool:
    return (index + 1 < count) and (((index + 1) % BATCH_FILES) != 0)


def upload_mode(overwrite: bool, more: bool) -> int:
    return (1 if overwrite else 0) | (MORE_FILES if more else 0)


def write_config(buf: bytearray, offset: int, size: int, mode: int, sha: bytes, path: str) -> None:
    assert len(sha) == 32
    path_bytes = path.encode("ascii")
    assert len(path_bytes) < 192
    struct.pack_into("<II", buf, offset + 16, size, mode)
    buf[offset + 24 : offset + 56] = sha
    buf[offset + 56 : offset + CONFIG_SIZE] = b"\x00" * (CONFIG_SIZE - 56)
    buf[offset + 56 : offset + 56 + len(path_bytes)] = path_bytes


def next_payload(nonce: bytes, size: int, sha: bytes, destination: str, overwrite: bool, more: bool) -> bytes:
    assert len(nonce) == 16
    buf = bytearray(CONFIG_SIZE)
    buf[0:16] = nonce
    write_config(buf, 0, size, upload_mode(overwrite, more), sha, destination)
    return bytes(buf)


def relocate_cold_init(rom: bytes) -> bytes:
    """Verbatim port of upload/image.rs::relocate_cold_init."""
    _exact("BootROM image", len(rom), BOOTROM_SIZE)
    code_size = ROM_END - ROM_START
    out = bytearray(COLD_INIT_SIZE)
    pool = code_size + 4
    for off in range(ROM_START, ROM_END, 4):
        instr = _u32(rom, off)
        pos = off - ROM_START
        if (instr & 0xFFFF0000) == 0xE59F0000:
            source = off + 8 + (instr & 0xFFF)
            if source + 4 > len(rom) or pool + 4 > len(out):
                raise RepriseError("BootROM literal outside relocation bounds")
            out[pool : pool + 4] = rom[source : source + 4]
            new_off = pool - pos - 8
            if not (0 <= new_off <= 0xFFF):
                raise RepriseError("Relocated BootROM literal offset out of range")
            instr = (instr & ~0xFFF) | new_off
            pool += 4
        elif (instr & 0x0E000000) == 0x0A000000:
            # Sign-extend 24-bit branch immediate and shift left by 2.
            imm24 = instr & 0x00FFFFFF
            if imm24 & 0x00800000:
                imm24 -= 0x01000000
            target = off + 8 + (imm24 << 2)
            if not (ROM_START <= target <= ROM_END):
                raise RepriseError("BootROM branch outside reset sequence")
        struct.pack_into("<I", out, pos, instr)
    skip_pool = 0xEA000000 | ((COLD_INIT_SIZE - code_size - 8) // 4)
    struct.pack_into("<I", out, code_size, skip_pool)
    return bytes(out)


def _check_slot(image: bytes, offset: int, tag: bytes, size: int) -> None:
    if offset < 0x800 or offset + size > len(image):
        raise RepriseError("Invalid helper patch slot bounds")
    if image.count(tag) != 1 or image[offset : offset + len(tag)] != tag:
        raise RepriseError(f"Invalid helper patch slot tag at {offset:#x}")
    if any(b != 0 for b in image[offset + len(tag) : offset + size]):
        raise RepriseError(f"Non-zero tail in helper patch slot at {offset:#x}")


@dataclass(frozen=True)
class UsbIdentity:
    vendor_id: int = 0x05AC
    product_id: int = 0x1261
    winusb: bool = False


@dataclass
class UploadHelper:
    bootrom_sha256: str
    image: bytes
    nonce_offset: int
    config_offset: int
    cold_init_offset: int
    storage_inspection: bool
    extension_inventory: bool
    extension_fingerprints: bool
    file_removal: bool
    batch_upload: bool
    hfs_batches: bool
    usb: UsbIdentity

    @classmethod
    def from_bytes(cls, image: bytes, manifest_bytes: bytes) -> "UploadHelper":
        m = json.loads(manifest_bytes.decode("utf-8"))
        usb_raw = m.get("usb") or {}
        usb = UsbIdentity(
            vendor_id=int(usb_raw.get("vendor_id", 0x05AC)),
            product_id=int(usb_raw.get("product_id", 0x1261)),
            winusb=bool(usb_raw.get("winusb", False)),
        )
        if usb.vendor_id == 0 or usb.product_id == 0 or (usb.winusb and usb.vendor_id == 0x05AC):
            raise RepriseError("Invalid upload helper USB identity")
        img_sha = hashlib.sha256(image).hexdigest()
        if (
            m.get("schema") != 3
            or m.get("mode") != "stream-file"
            or m.get("rom_sha256") != SUPPORTED_BOOTROM_SHA256
            or not (0x810 <= len(image) <= 0x1EFF0)
            or (len(image) % 16 != 0)
            or m.get("bytes") != len(image)
            or m.get("sha256") != img_sha
            or image[:8] != b"87021.0\x02"
            or _u32(image, 8) != 0
            or _u32(image, 12) != len(image) - 0x800
        ):
            raise RepriseError("Helper image/manifest mismatch")

        nonce_off = int(m["nonce_offset"])
        config_off = int(m["config_offset"])
        cold_off = int(m["cold_init_offset"])
        _check_slot(image, nonce_off, NONCE_TAG, 16)
        _check_slot(image, config_off, UPLOAD_TAG, CONFIG_SIZE)
        _check_slot(image, cold_off, COLD_INIT_TAG, COLD_INIT_SIZE)
        slots = sorted([(nonce_off, 16), (config_off, CONFIG_SIZE), (cold_off, COLD_INIT_SIZE)])
        if (cold_off % 4 != 0) or any(
            slots[i][0] + slots[i][1] > slots[i + 1][0] for i in range(len(slots) - 1)
        ):
            raise RepriseError("Misaligned or overlapping helper slots")

        return cls(
            bootrom_sha256=m["rom_sha256"],
            image=image,
            nonce_offset=nonce_off,
            config_offset=config_off,
            cold_init_offset=cold_off,
            storage_inspection=bool(m.get("storage_inspection", False)),
            extension_inventory=bool(m.get("extension_inventory", False)),
            extension_fingerprints=bool(m.get("extension_fingerprints", False)),
            file_removal=bool(m.get("file_removal", False)),
            batch_upload=bool(m.get("batch_upload", False)),
            hfs_batches=bool(m.get("hfs_batches", False)),
            usb=usb,
        )

    @classmethod
    def from_zip(cls, bundle_zip: Path) -> "UploadHelper":
        with zipfile.ZipFile(bundle_zip, "r") as zf:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            uh = manifest["components"]["usb_helper"]
            if uh.get("format") != "reprise-upload-v3":
                raise RepriseError(f"Unsupported usb_helper format: {uh.get('format')}")
            desc_hash = uh["files"]["descriptor"]
            img_hash = uh["files"]["image"]

            def read_blob(h: str) -> bytes:
                for candidate in (f"{h}.blob", f"blobs/{h}.blob", h):
                    try:
                        data = zf.read(candidate)
                        if hashlib.sha256(data).hexdigest() != h:
                            raise RepriseError(f"Bundle blob SHA-256 mismatch for {candidate}")
                        return data
                    except KeyError:
                        continue
                raise RepriseError(f"Blob {h} not found in {bundle_zip}")

            desc_bytes = read_blob(desc_hash)
            img_bytes = read_blob(img_hash)
        return cls.from_bytes(img_bytes, desc_bytes)

    def validate_platform(self) -> None:
        if sys.platform == "win32" and not self.usb.winusb:
            raise RepriseError(
                "This bundle's upload helper lacks Windows WinUSB support."
            )

    def _prepare_config(
        self, rom: bytes, nonce: bytes, size: int, mode: int, sha: bytes, destination: str
    ) -> bytes:
        _exact("BootROM image", len(rom), BOOTROM_SIZE)
        if hashlib.sha256(rom).hexdigest() != self.bootrom_sha256:
            raise RepriseError("Unsupported BootROM for upload helper")
        cold_init = relocate_cold_init(rom)
        out = bytearray(self.image)
        out[self.cold_init_offset : self.cold_init_offset + COLD_INIT_SIZE] = cold_init
        out[self.nonce_offset : self.nonce_offset + 16] = nonce
        write_config(out, self.config_offset, size, mode, sha, destination)
        return bytes(out)

    def prepare_upload(
        self, rom: bytes, nonce: bytes, size: int, sha: bytes, destination: str, overwrite: bool, more: bool
    ) -> bytes:
        validate_destination(destination)
        return self._prepare_config(
            rom, nonce, size, upload_mode(overwrite, more), sha, destination
        )

    def prepare_storage(self, rom: bytes, nonce: bytes, size: int, mode: int) -> bytes:
        return self._prepare_config(
            rom, nonce, size, mode, b"\x00" * 32, "/Reprise/Firmware/loader.bin"
        )


HELPER_ERROR_REASONS = {
    -301: "Disk layout does not match the supported data partition",
    -302: "Invalid upload path or size",
    -303: "Disk layout does not match the supported data partition",
    -304: "Destination exists; use --overwrite to replace it",
    -305: "Uploaded content differs from the input hash",
    -306: "Failed to flush the temporary file",
    -307: "Failed to close the file",
    -308: "Failed to remount the data partition for readback",
    -309: "Temporary file could not be reopened with the expected size",
    -310: "Temporary file could not be created",
    -311: "Failed to write the temporary file",
    -312: "Failed to write the temporary file",
    -313: "Disk readback verification failed",
    -314: "Disk readback verification failed",
    -315: "Failed to close the file",
    -316: "Failed to replace the destination",
    -317: "Destination does not read back as uploaded",
    -318: "The session ended before its HFS+ batch was published",
    -320: "Failed to close the file",
    -321: "Failed to unmount the data partition",
    -322: "Not enough free space on the data partition",
    -323: "Mac-formatted disk (Apple Partition Map) without a supported HFS+ volume",
    -324: "Unsupported or inconsistent HFS+ volume or catalog",
    -325: "HFS+ disk read, write, or verification failed",
    -326: "HFS+ volume was not cleanly unmounted",
    -330: "Failed to locate or validate HFS+ partition in APM",
    -331: "Unsupported HFS+ volume signature or version",
    -332: "HFS+ volume is marked inconsistent",
    -333: "Invalid HFS+ volume size or allocation block geometry",
    -334: "Failed to read primary HFS+ volume header",
    -335: "Failed to read alternate HFS+ volume header",
    -336: "Alternate HFS+ volume header disagrees with primary",
    -337: "HFS+ volume is locked or content-protected",
    -338: "HFS+ free block count exceeds volume size",
    -339: "Invalid or unreadable HFS+ journal information block",
    -340: "HFS+ journal is not internal to the volume",
    -341: "HFS+ journal extends outside the volume or is too small",
    -342: "Failed to read HFS+ journal header",
    -343: "Invalid HFS+ journal header, checksum or geometry",
    -344: "HFS+ journal contains pending transactions",
    -345: "Invalid inline extents for HFS+ catalog",
    -346: "HFS+ catalog requires extents-overflow support",
    -347: "Invalid inline extents for HFS+ allocation bitmap",
    -348: "HFS+ allocation bitmap requires extents-overflow support",
    -349: "HFS+ allocation bitmap is too small",
    -350: "Failed to read HFS+ catalog header",
    -351: "Unsupported HFS+ catalog header node or key attributes",
    -352: "Invalid HFS+ catalog node size or tree length",
    -353: "Invalid HFS+ catalog leaf bounds",
    -354: "Invalid HFS+ catalog record during root-file lookup",
    -355: "Unreadable or inconsistent HFS+ catalog leaf",
    -358: "Could not read extension inventory or migration receipt",
    -411: "USB disconnected during upload",
    -412: "Incomplete USB transfer",
    -415: "Upload helper timed out",
    -416: "Upload aborted",
}


def helper_error_msg(rc: int, errno: int) -> str:
    reason = HELPER_ERROR_REASONS.get(rc, "Upload helper failed")
    return f"{reason} (code {rc}, errno {errno})"


@dataclass(frozen=True)
class HelperStatus:
    raw: bytes

    @classmethod
    def parse(cls, raw: bytes, nonce: bytes, size: int) -> "HelperStatus":
        _exact("Upload status", len(raw), RESULT_SIZE)
        failures: list[str] = []
        for off, expected, name in (
            (0, 0x55504C32, "magic"),
            (4, 2, "version"),
            (32, size, "size"),
        ):
            actual = _u32(raw, off)
            if actual != expected:
                failures.append(f"{name}: expected {expected}, received {actual}")
        if raw[8:24] != nonce:
            failures.append("nonce does not match the launched session")
        for off, limit, name in (
            (36, size, "received"),
            (40, _u32(raw, 36), "written"),
            (44, size, "verified"),
        ):
            if _u32(raw, off) > limit:
                failures.append(f"{name}: {_u32(raw, off)} exceeds {limit}")
        for off, lo, hi, name in (
            (24, 1, 4, "state"),
            (48, 1, 15, "endpoint"),
            (52, 0, 1, "high_speed"),
        ):
            actual = _u32(raw, off)
            if not (lo <= actual <= hi):
                failures.append(f"{name}: {actual} outside {lo}..={hi}")
        st = cls(raw=bytes(raw))
        if failures:
            prefix = ""
            if _u32(raw, 0) == 0x55504C32 and _u32(raw, 4) == 2 and raw[8:24] == nonce and st.rc != 0:
                prefix = f"{helper_error_msg(st.rc, st.errno)}; "
            raise RepriseError(f"{prefix}Upload status mismatch: {'; '.join(failures)}; {st.summary()}")
        return st

    @property
    def state(self) -> int:
        return _u32(self.raw, 24)

    @property
    def rc(self) -> int:
        return _i32(self.raw, 28)

    @property
    def size(self) -> int:
        return _u32(self.raw, 32)

    @property
    def received(self) -> int:
        return _u32(self.raw, 36)

    @property
    def written(self) -> int:
        return _u32(self.raw, 40)

    @property
    def verified(self) -> int:
        return _u32(self.raw, 44)

    @property
    def endpoint(self) -> int:
        return _u32(self.raw, 48)

    @property
    def high_speed(self) -> int:
        return _u32(self.raw, 52)

    @property
    def errno(self) -> int:
        return _u32(self.raw, 56)

    @property
    def rejected(self) -> int:
        return _u32(self.raw, 60)

    def summary(self) -> str:
        return (
            f"Helper status: state={self.state}, rc={self.rc}, errno={self.errno}, "
            f"size={self.size}, received={self.received}, written={self.written}, "
            f"verified={self.verified}, endpoint={self.endpoint}, "
            f"high_speed={self.high_speed}, rejected={self.rejected}"
        )

    def verify_complete(self, sha: bytes, destination: str) -> None:
        b = self.raw
        if self.rc != 0:
            path_raw = b[128:]
            nul = path_raw.find(0)
            path_str = (path_raw[:nul] if nul != -1 else path_raw).decode("utf-8", errors="replace")
            msg = helper_error_msg(self.rc, self.errno)
            if self.rc == -308 and _u32(b, 96) == 0x524D5431:
                mounts = _i32(b, 100)
                elapsed = _u32(b, 104)
                ata_rc = _u32(b, 108)
                detail = f"{msg} (mounted volumes={mounts}, remount={elapsed} us"
                if ata_rc != 0:
                    lba = _u32(b, 112) | (_u32(b, 116) << 32)
                    detail += f", ATA rc={ata_rc:#010x}, LBA={lba}"
                raise RepriseError(detail + ")")
            if path_str != destination:
                raise RepriseError(f"{msg} ({path_str})")
            raise RepriseError(msg)
        if (
            self.state != STATE_COMPLETE
            or self.rc != 0
            or self.errno != 0
            or self.rejected != 0
            or any(_u32(b, off) != self.size for off in (36, 40, 44))
            or b[64:96] != sha
            or b[96:128] != sha
        ):
            raise RepriseError(
                f"Upload verification failed: state={self.state}, rc={self.rc}, "
                f"errno={self.errno}, written={self.written}, verified={self.verified}"
            )
        expected_path = destination.encode("ascii").ljust(192, b"\x00")
        if b[128:] != expected_path:
            raise RepriseError("Upload destination mismatch")


# ---------------------------------------------------------------------------
# Diagnostics Decoders (port of upload/diagnostics.rs)
# ---------------------------------------------------------------------------

LAYOUT_REASONS = {
    0: "passed",
    1: "unsupported physical sector size",
    2: "failed to read the partition table",
    3: "invalid MBR signature",
    4: "no MBR FAT32 partition",
    5: "multiple FAT32 partitions",
    6: "failed to read the FAT32 boot sector",
    7: "invalid FAT32 sector size",
    8: "FAT32 partition has an invalid start or extends beyond disk capacity",
    9: "FAT32 boot-sector location does not match the partition start",
    10: "unsupported or inconsistent FAT32 geometry",
    11: "invalid FAT32 boot-sector signature",
    12: "cluster count is outside the FAT32 range",
    13: "FAT is too small for the volume's cluster count",
    14: "root cluster is outside the data region",
    15: "another partition has an invalid start or extends beyond disk capacity",
    16: "another partition overlaps the FAT32 data partition",
    17: "cluster size is zero or not a power of two",
    18: "reserved-sector count is zero",
    19: "FAT count must be one or two",
    20: "FAT32 table size is zero",
    21: "FAT32 volume is larger than its partition-table length",
    22: "reserved sectors and FAT tables leave no data region",
    23: "FAT32 legacy root-entry count must be zero",
    24: "FAT32 legacy 16-bit volume size must be zero",
    25: "FAT32 legacy 16-bit FAT size must be zero",
    26: "unsupported FAT32 filesystem version",
    27: "Apple Partition Map detected; the HFS+ volume is checked instead",
}

ATTEMPT_REASONS = {
    0: "header accepted",
    1: "read failed",
    2: "repeat read failed",
    3: "repeated reads differ",
    4: "invalid boot signature",
    5: "invalid FAT sector size",
    6: "skipped: partition exceeds disk or address range",
    7: "other partition header",
    8: "inner MBR candidate",
    9: "inner FAT32 candidate",
}


def log_storage_diagnostics(raw: bytes, log: Callable[[str], None]) -> None:
    _exact("Storage diagnostics", len(raw), DIAGNOSTICS_SIZE)
    if _u32(raw, 0) != 0x53544731 or _u32(raw, 4) != 1:
        raise RepriseError("Unrecognized storage diagnostics format")
    sectors = _u32(raw, 12) | (_u32(raw, 16) << 32)
    log(f"Disk: {sectors} sectors; sector size: {_u32(raw, 8)} bytes; battery: {_u32(raw, 20)} mV")
    log(
        f"Layout reads: mask={_u32(raw, 32):#x}; MBR rc={_i32(raw, 36)}; "
        f"partition rc=[{_i32(raw, 40)}, {_i32(raw, 44)}, {_i32(raw, 48)}, {_i32(raw, 52)}]"
    )
    for i in range(4):
        p = raw[56 + i * 64 : 56 + (i + 1) * 64]
        if _u32(p, 0) == 0 and _u32(p, 8) == 0:
            continue
        log(
            f"Partition {i + 1}: type={_u32(p, 0):#04x}; start={_u32(p, 4)}; "
            f"length={_u32(p, 8)}; boot-sector read LBA={_u32(p, 12)}"
        )
        if _u32(p, 0) in (0x0B, 0x0C):
            log(
                f"Partition {i + 1} FAT32: sector bytes={_u32(p, 16)}; cluster sectors={_u32(p, 20)}; "
                f"reserved={_u32(p, 24)}; FATs={_u32(p, 28)}; vol sectors={_u32(p, 32)}; "
                f"FAT sectors={_u32(p, 36)}; root cluster={_u32(p, 40)}; flags={_u32(p, 44):#x}"
            )
            raw_start = _u32(p, 4)
            start = _u32(p, 12)
            if raw_start != 0 and start % raw_start == 0 and (start // raw_start) in (1, 2, 4, 8):
                scale = start // raw_start
                end = start + _u32(p, 8) * scale
                log(
                    f"Partition {i + 1} bounds in 512-byte sectors: start={start}; end={end}; capacity={sectors}"
                )
    err = _u32(raw, 24)
    log(f"Layout validation: {LAYOUT_REASONS.get(err, 'unknown')} (check {err}, partition {_u32(raw, 28)})")


def log_storage_probe(raw: bytes, log: Callable[[str], None]) -> int:
    _exact("Storage probe", len(raw), PROBE_SIZE)
    if _u32(raw, 0) != 0x53545031 or _u32(raw, 4) != 1 or _u32(raw, 8) > 20:
        raise RepriseError("Unrecognized storage probe format")

    def clean(bs: bytes) -> str:
        return "".join(chr(b) if 32 <= b <= 126 else " " for b in bs).strip()

    flags = _u32(raw, 12)
    mode = _u32(raw, 16)
    if flags & 1:
        transfer = "CE-ATA"
    elif (flags & 2) == 0:
        transfer = "PIO"
    elif (mode & 0xF0) == 0x40:
        transfer = f"UDMA{mode & 0xF}"
    elif (mode & 0xF0) == 0x20:
        transfer = f"MWDMA{mode & 0xF}"
    else:
        transfer = f"DMA ({mode:#x})"
    lba_bits = 48 if (flags & 4) else 28
    log(
        f'ATA: model="{clean(raw[32:72])}"; firmware="{clean(raw[72:80])}"; '
        f"transfer={transfer}; addressing=LBA{lba_bits}; PIO timing={_u32(raw, 20):#x}"
    )
    log(
        f"ATA sectors: logical={_u32(raw, 24)} bytes; reported physical={_u32(raw, 28)} bytes; "
        f"driver physical multiplier={_u32(raw, 92)}; "
        f"identify[106,117,118]=[{_u32(raw, 80):#06x}, {_u32(raw, 84):#06x}, {_u32(raw, 88):#06x}]"
    )
    return _u32(raw, 8)


def log_storage_attempt(
    raw: bytes, index: int, directory: Optional[Path], log: Callable[[str], None]
) -> None:
    _exact("Storage read attempt", len(raw), ATTEMPT_SIZE)
    slot = _u32(raw, 0)
    mult = _u32(raw, 4)
    lba = _u32(raw, 8) | (_u32(raw, 28) << 32)
    rc = _i32(raw, 12)
    repeat_rc = _i32(raw, 16)
    result = _u32(raw, 24)
    if slot > 4 or mult not in (1, 2, 4, 8) or result > 9:
        raise RepriseError("Invalid storage read attempt")
    label = "MBR" if slot == 0 else f"Partition {slot}"
    matches = "unavailable"
    if rc == 0 and repeat_rc == 0:
        matches = "yes" if _u32(raw, 20) == 1 else "no"
    if rc == 0:
        sec = raw[32:544]
        fat_bps = struct.unpack_from("<H", sec, 11)[0]
        header = (
            f"signature={sec[510]:02x}{sec[511]:02x}; FAT sector bytes={fat_bps}; "
            f"all zero={all(b == 0 for b in sec)}"
        )
    else:
        header = "header unavailable"
    log(
        f"{label} read: multiplier={mult}; LBA={lba}; rc={rc}; repeat rc={repeat_rc}; "
        f"match={matches}; {header}; {ATTEMPT_REASONS[result]}"
    )
    if directory is not None:
        directory.mkdir(parents=True, exist_ok=True)
        for read_idx, code in enumerate((rc, repeat_rc)):
            if code != 0:
                continue
            name = f"storage-{index:02d}-p{slot}-x{mult}-lba{lba}-read{read_idx + 1}.bin"
            (directory / name).write_bytes(raw[32 + read_idx * 512 : 32 + (read_idx + 1) * 512])
            log(f"Saved sector: {name}")


# ---------------------------------------------------------------------------
# Native Windows Apple DFU Driver Transport (port of usb/apple.rs + apple_packet.rs)
# ---------------------------------------------------------------------------

HEADER_SIZE = 8


def apple_make_packet(ty: int, request: int, value: int, index: int, size: int) -> bytearray:
    if size < 0 or size > 0xFFFF:
        raise RepriseError("Apple DFU control transfer is too large")
    pkt = bytearray(HEADER_SIZE + size)
    struct.pack_into("<BBHHH", pkt, 0, ty & 0xFF, request & 0xFF, value & 0xFFFF, index & 0xFFFF, size)
    return pkt


def apple_payload_length(transferred: int, capacity: int) -> int:
    if not (HEADER_SIZE <= transferred <= HEADER_SIZE + capacity):
        raise RepriseError(f"Invalid Apple DFU transfer length {transferred}")
    return transferred - HEADER_SIZE


if sys.platform == "win32":
    ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", ctypes.c_uint32),
            ("Data2", ctypes.c_uint16),
            ("Data3", ctypes.c_uint16),
            ("Data4", ctypes.c_uint8 * 8),
        ]

    class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
        _fields_ = [
            ("cbSize", wt.DWORD),
            ("InterfaceClassGuid", GUID),
            ("Flags", wt.DWORD),
            ("Reserved", ULONG_PTR),
        ]

    class OVERLAPPED(ctypes.Structure):
        _fields_ = [
            ("Internal", ULONG_PTR),
            ("InternalHigh", ULONG_PTR),
            ("Offset", wt.DWORD),
            ("OffsetHigh", wt.DWORD),
            ("hEvent", wt.HANDLE),
        ]

    APPLE_DFU_GUID = GUID(
        0xB8085869,
        0xFEB9,
        0x404B,
        (ctypes.c_uint8 * 8)(0x8C, 0xB1, 0x1E, 0x5C, 0x14, 0xFA, 0x8C, 0x54),
    )

    DIGCF_PRESENT = 0x00000002
    DIGCF_DEVICEINTERFACE = 0x00000010
    GENERIC_READ = 0x80000000
    GENERIC_WRITE = 0x40000000
    FILE_SHARE_READ = 0x00000001
    FILE_SHARE_WRITE = 0x00000002
    OPEN_EXISTING = 3
    FILE_FLAG_OVERLAPPED = 0x40000000
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    ERROR_FILE_NOT_FOUND = 2
    ERROR_SEM_TIMEOUT = 121
    ERROR_INSUFFICIENT_BUFFER = 122
    ERROR_NO_MORE_ITEMS = 259
    WAIT_TIMEOUT = 258
    ERROR_IO_PENDING = 997
    ERROR_DEVICE_NOT_CONNECTED = 1167
    ERROR_NO_SUCH_DEVICE = 433

    # Detail struct cbSize is 8 on 64-bit Windows, 6 on 32-bit Windows.
    DETAIL_DATA_CBSIZE = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6

    _setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _setupapi.SetupDiGetClassDevsW.argtypes = [
        ctypes.POINTER(GUID),
        wt.LPCWSTR,
        wt.HWND,
        wt.DWORD,
    ]
    _setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p

    _setupapi.SetupDiEnumDeviceInterfaces.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(GUID),
        wt.DWORD,
        ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
    ]
    _setupapi.SetupDiEnumDeviceInterfaces.restype = wt.BOOL

    _setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
        ctypes.c_void_p,
        wt.DWORD,
        ctypes.POINTER(wt.DWORD),
        ctypes.c_void_p,
    ]
    _setupapi.SetupDiGetDeviceInterfaceDetailW.restype = wt.BOOL

    _setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
    _setupapi.SetupDiDestroyDeviceInfoList.restype = wt.BOOL

    _kernel32.CreateFileW.argtypes = [
        wt.LPCWSTR,
        wt.DWORD,
        wt.DWORD,
        ctypes.c_void_p,
        wt.DWORD,
        wt.DWORD,
        wt.HANDLE,
    ]
    _kernel32.CreateFileW.restype = ctypes.c_void_p

    _kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    _kernel32.CloseHandle.restype = wt.BOOL

    _kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR]
    _kernel32.CreateEventW.restype = ctypes.c_void_p

    _kernel32.ReadFile.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        wt.DWORD,
        ctypes.POINTER(wt.DWORD),
        ctypes.POINTER(OVERLAPPED),
    ]
    _kernel32.ReadFile.restype = wt.BOOL

    _kernel32.WriteFile.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        wt.DWORD,
        ctypes.POINTER(wt.DWORD),
        ctypes.POINTER(OVERLAPPED),
    ]
    _kernel32.WriteFile.restype = wt.BOOL

    _kernel32.GetOverlappedResultEx.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(OVERLAPPED),
        ctypes.POINTER(wt.DWORD),
        wt.DWORD,
        wt.BOOL,
    ]
    _kernel32.GetOverlappedResultEx.restype = wt.BOOL

    _kernel32.GetOverlappedResult.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(OVERLAPPED),
        ctypes.POINTER(wt.DWORD),
        wt.BOOL,
    ]
    _kernel32.GetOverlappedResult.restype = wt.BOOL

    _kernel32.CancelIoEx.argtypes = [ctypes.c_void_p, ctypes.POINTER(OVERLAPPED)]
    _kernel32.CancelIoEx.restype = wt.BOOL

    def _win_error(operation: str, code: int) -> UsbError:
        if code in (WAIT_TIMEOUT, ERROR_SEM_TIMEOUT):
            return UsbError(operation, "timeout", f"WinError {code}")
        if code in (ERROR_DEVICE_NOT_CONNECTED, ERROR_NO_SUCH_DEVICE, ERROR_FILE_NOT_FOUND):
            return UsbError(operation, "no_device", f"WinError {code}")
        return UsbError(operation, "other", str(ctypes.WinError(code)))

    def list_apple_dfu_paths() -> list[str]:
        hdev = _setupapi.SetupDiGetClassDevsW(
            ctypes.byref(APPLE_DFU_GUID),
            None,
            None,
            DIGCF_PRESENT | DIGCF_DEVICEINTERFACE,
        )
        if not hdev or hdev == INVALID_HANDLE_VALUE:
            raise _win_error("Apple DFU enumeration", ctypes.get_last_error())
        paths: list[str] = []
        try:
            idx = 0
            while True:
                iface = SP_DEVICE_INTERFACE_DATA()
                iface.cbSize = ctypes.sizeof(SP_DEVICE_INTERFACE_DATA)
                ok = _setupapi.SetupDiEnumDeviceInterfaces(
                    hdev, None, ctypes.byref(APPLE_DFU_GUID), idx, ctypes.byref(iface)
                )
                if not ok:
                    code = ctypes.get_last_error()
                    if code == ERROR_NO_MORE_ITEMS:
                        break
                    raise _win_error("Apple DFU interface enumeration", code)
                idx += 1
                required = wt.DWORD(0)
                _setupapi.SetupDiGetDeviceInterfaceDetailW(
                    hdev, ctypes.byref(iface), None, 0, ctypes.byref(required), None
                )
                code = ctypes.get_last_error()
                if code != ERROR_INSUFFICIENT_BUFFER or required.value < DETAIL_DATA_CBSIZE:
                    raise _win_error("Apple DFU interface size", code)
                buf = ctypes.create_string_buffer(required.value)
                struct.pack_into("<I", buf, 0, DETAIL_DATA_CBSIZE)
                ok = _setupapi.SetupDiGetDeviceInterfaceDetailW(
                    hdev, ctypes.byref(iface), buf, required.value, None, None
                )
                if not ok:
                    raise _win_error("Apple DFU interface path", ctypes.get_last_error())
                raw_u16 = buf.raw[4:]
                path = raw_u16.decode("utf-16-le").split("\x00", 1)[0]
                if path.lower().startswith("\\\\?\\usb#vid_05ac&pid_1223#"):
                    paths.append(path)
        finally:
            _setupapi.SetupDiDestroyDeviceInfoList(hdev)
        return paths

    class AppleDfuTransport:
        backend_name = "Apple DFU (\\PIPE0)"

        def __init__(self, device_handle: int, pipe_handle: int) -> None:
            self._device = device_handle
            self._pipe = pipe_handle
            self.timeout_ms = 2000

        @classmethod
        def open(cls, dfu_count: int) -> Optional["AppleDfuTransport"]:
            paths = list_apple_dfu_paths()
            if not paths:
                return None
            if dfu_count != 1 or len(paths) != 1:
                raise RepriseError(
                    "Connect only one DFU iPod when using the Apple DFU driver"
                )
            path = paths[0]
            dev = _kernel32.CreateFileW(
                path,
                GENERIC_READ | GENERIC_WRITE,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                None,
                OPEN_EXISTING,
                0,
                None,
            )
            if not dev or dev == INVALID_HANDLE_VALUE:
                raise _win_error(
                    "Apple DFU open (close iTunes and other USB tools)",
                    ctypes.get_last_error(),
                )
            pipe = _kernel32.CreateFileW(
                path + "\\PIPE0",
                GENERIC_READ | GENERIC_WRITE,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                None,
                OPEN_EXISTING,
                FILE_FLAG_OVERLAPPED,
                None,
            )
            if not pipe or pipe == INVALID_HANDLE_VALUE:
                code = ctypes.get_last_error()
                _kernel32.CloseHandle(dev)
                raise _win_error(
                    "Apple DFU PIPE0 open (close iTunes and other USB tools)", code
                )
            return cls(dev, pipe)

        def close(self) -> None:
            if self._pipe:
                _kernel32.CloseHandle(self._pipe)
                self._pipe = 0
            if self._device:
                _kernel32.CloseHandle(self._device)
                self._device = 0

        def _transfer(self, wire: bytearray, is_read: bool) -> int:
            op = "Apple DFU control read" if is_read else "Apple DFU control write"
            ev = _kernel32.CreateEventW(None, True, False, None)
            if not ev:
                raise _win_error(op, ctypes.get_last_error())
            try:
                ov = OVERLAPPED()
                ov.hEvent = ev
                c_buf = (ctypes.c_char * len(wire)).from_buffer(wire)
                transferred = wt.DWORD(0)
                if is_read:
                    ok = _kernel32.ReadFile(
                        self._pipe, c_buf, len(wire), ctypes.byref(transferred), ctypes.byref(ov)
                    )
                else:
                    ok = _kernel32.WriteFile(
                        self._pipe, c_buf, len(wire), ctypes.byref(transferred), ctypes.byref(ov)
                    )
                if not ok:
                    code = ctypes.get_last_error()
                    if code != ERROR_IO_PENDING:
                        raise _win_error(op, code)
                    ms = max(1, min(int(self.timeout_ms), 0xFFFFFFFE))
                    ok2 = _kernel32.GetOverlappedResultEx(
                        self._pipe, ctypes.byref(ov), ctypes.byref(transferred), ms, False
                    )
                    if not ok2:
                        code2 = ctypes.get_last_error()
                        _kernel32.CancelIoEx(self._pipe, ctypes.byref(ov))
                        _kernel32.GetOverlappedResult(
                            self._pipe, ctypes.byref(ov), ctypes.byref(transferred), True
                        )
                        raise _win_error(op, code2)
                return apple_payload_length(transferred.value, len(wire) - HEADER_SIZE)
            finally:
                _kernel32.CloseHandle(ev)

        def read(self, ty: int, req: int, val: int, idx: int, size: int) -> bytes:
            wire = apple_make_packet(ty, req, val, idx, size)
            n = self._transfer(wire, True)
            return bytes(wire[HEADER_SIZE : HEADER_SIZE + n])

        def write(self, ty: int, req: int, val: int, idx: int, data: bytes) -> int:
            wire = apple_make_packet(ty, req, val, idx, len(data))
            wire[HEADER_SIZE:] = data
            return self._transfer(wire, False)

else:

    def list_apple_dfu_paths() -> list[str]:
        return []

    class AppleDfuTransport:  # type: ignore[no-redef]
        backend_name = "Apple DFU (unsupported on non-Windows)"

        @classmethod
        def open(cls, dfu_count: int):
            return None


# ---------------------------------------------------------------------------
# libusb (pyusb + libusb_package) Transport & Discovery
# ---------------------------------------------------------------------------


def _get_usb_modules():
    import usb.core
    import usb.util

    backend = None
    try:
        import libusb_package

        backend = libusb_package.get_libusb1_backend()
    except Exception:
        pass
    return usb.core, usb.util, backend


def _classify_usb_error(operation: str, exc: Exception) -> UsbError:
    errno = getattr(exc, "errno", None)
    backend_err = getattr(exc, "backend_error_code", None)
    msg = str(exc)
    # libusb error codes: -1 IO, -3 ACCESS, -4 NO_DEVICE, -5 NOT_FOUND, -7 TIMEOUT, -9 PIPE, -12 NOT_SUPPORTED
    if backend_err == -7 or "timed out" in msg.lower() or errno in (110, 10060):
        kind = "timeout"
    elif backend_err == -4 or "no such device" in msg.lower():
        kind = "no_device"
    elif backend_err == -9 or "pipe" in msg.lower():
        kind = "pipe"
    elif backend_err == -12 or isinstance(exc, NotImplementedError) or "not supported" in msg.lower():
        kind = "not_supported"
    elif backend_err == -3 or "access" in msg.lower():
        kind = "access"
    elif backend_err == -5 or "not found" in msg.lower():
        kind = "not_found"
    elif backend_err == -1 or "input/output" in msg.lower():
        kind = "io"
    else:
        kind = "other"
    return UsbError(operation, kind, msg)


@dataclass(frozen=True)
class DeviceInfo:
    bus: int
    address: int
    port_path: tuple[int, ...]
    vendor_id: int
    product_id: int
    mode: str
    dfu_candidate: bool


def _port_path(dev) -> tuple[int, ...]:
    ports = getattr(dev, "port_numbers", None)
    if ports:
        return tuple(int(p) for p in ports)
    p = getattr(dev, "port_number", None)
    if p:
        return (int(p),)
    return ()


def discover_apple_devices() -> list[tuple[object, DeviceInfo]]:
    usb_core, _, backend = _get_usb_modules()
    found: list[tuple[object, DeviceInfo]] = []
    devs = usb_core.find(find_all=True, idVendor=APPLE_VID, backend=backend) or []
    for dev in devs:
        pid = int(dev.idProduct)
        if pid == CLASSIC_DFU_PID:
            mode = "BootROM DFU (Classic/Nano 3G shared ID)"
        elif pid in (0x1241, 0x1245, 0x1247, 0x1250):
            mode = "Classic WTF recovery (not BootROM DFU)"
        elif pid == 0x1242:
            mode = "Nano 3G WTF recovery (unsupported)"
        elif pid == 0x1261:
            mode = "Classic disk/normal mode (not DFU)"
        else:
            continue
        info = DeviceInfo(
            bus=int(dev.bus),
            address=int(dev.address),
            port_path=_port_path(dev),
            vendor_id=APPLE_VID,
            product_id=pid,
            mode=mode,
            dfu_candidate=(pid == CLASSIC_DFU_PID),
        )
        found.append((dev, info))
    return found


class LibusbDfuTransport:
    backend_name = "libusb"

    def __init__(self, dev) -> None:
        self._dev = dev
        self.timeout_ms = 2000

    def close(self) -> None:
        try:
            import usb.util

            usb.util.release_interface(self._dev, 0)
            usb.util.dispose_resources(self._dev)
        except Exception:
            pass

    def read(self, ty: int, req: int, val: int, idx: int, size: int) -> bytes:
        try:
            data = self._dev.ctrl_transfer(ty, req, val, idx, size, timeout=self.timeout_ms)
            return bytes(data)
        except Exception as exc:
            raise _classify_usb_error("control read", exc) from exc

    def write(self, ty: int, req: int, val: int, idx: int, data: bytes) -> int:
        if sys.platform == "linux" and ty == 0x21 and req == 1 and data:
            time.sleep(0.001)
        try:
            return int(self._dev.ctrl_transfer(ty, req, val, idx, data, timeout=self.timeout_ms))
        except Exception as exc:
            raise _classify_usb_error("control write", exc) from exc


# ---------------------------------------------------------------------------
# DFU Protocol (1:1 port of dfu.rs + decrypt.rs::aes_exchange)
# ---------------------------------------------------------------------------


class Dfu:
    def __init__(self, transport) -> None:
        self.transport = transport

    def state(self) -> int:
        resp = self.transport.read(0xA1, 5, 0, 0, 1)
        _exact("DFU GETSTATE", len(resp), 1)
        return resp[0]

    def command(self, req: int) -> None:
        n = self.transport.write(0x21, req, 0, 0, b"")
        _exact("DFU command", n, 0)

    def idle(self) -> None:
        st = self.state()
        if st == 2:
            return
        if st == 10:
            self.command(4)  # CLRSTATUS
        elif st in (3, 5, 9):
            self.command(6)  # ABORT
        else:
            raise RepriseError(f"Cannot clean DFU state {st}; re-enter fresh DFU")
        st2 = self.state()
        if st2 != 2:
            raise RepriseError(f"DFU cleanup ended in state {st2}, expected dfuIDLE (2)")

    def rom_clean(self) -> None:
        self.command(4)
        st = self.state()
        if st != 2:
            raise RepriseError(f"Probe cleanup returned DFU state {st}")

    def execute(self, payload: bytes) -> bytes:
        if len(payload) + PREFIX_SIZE > 0x400:
            raise RepriseError("Read payload exceeds DFU buffer")
        self.rom_clean()
        dl = b"Z" * PREFIX_SIZE + payload
        n = self.transport.write(0x21, 1, 0, 0, dl)
        _exact("Probe download", n, len(dl))
        self.rom_clean()
        init = self.transport.read(0xA1, 2, 0, 0, 64)
        _exact("Probe initial upload", len(init), 64)
        resp = self.transport.read(0xA0, 0xFE, 0xEAFF, 6, 64)
        _exact("Probe response", len(resp), 64)
        return resp

    def reply(self, wire: bytes, response_size: int) -> bytes:
        if len(wire) <= PREFIX_SIZE or len(wire) > 0x400 or not (1 <= response_size <= 528):
            raise RepriseError("Invalid probe reply layout")
        self.rom_clean()
        n = self.transport.write(0x21, 1, 0, 0, wire)
        _exact("Fast probe download", n, len(wire))
        self.rom_clean()
        init = self.transport.read(0xA1, 2, 0, 0, 64)
        _exact("Fast probe initial upload", len(init), 64)
        resp = self.transport.read(0xA0, 0xFE, 0xEAFF, 6, response_size)
        _exact("Fast probe response", len(resp), response_size)
        return resp

    def fast_exchange(self, wire: bytes, data_size: int) -> bytes:
        if len(wire) <= PREFIX_SIZE or len(wire) > 0x400 or not (1 <= data_size <= 512):
            raise RepriseError("Invalid fast reply layout")
        resp = self.reply(wire, data_size + 16)
        status = _u32(resp, 0)
        if status != 0:
            raise RepriseError(f"Fast probe ROM status {status:#x}")
        return resp[16:]

    def aes_exchange(self, ciphertext: bytes, iv: bytes, code: bytes) -> bytes:
        size = len(ciphertext)
        if (
            not (16 <= size <= 512)
            or (size % 16 != 0)
            or len(iv) != 16
            or not code
            or PREFIX_SIZE + len(code) > 0x400
        ):
            raise RepriseError("Invalid fast AES exchange layout")
        wire = bytearray(PREFIX_SIZE)
        struct.pack_into("<I", wire, 0, 0xFFFFFFFF)
        wire[16 : 16 + size] = ciphertext
        wire[16 + size : 32 + size] = iv
        wire.extend(code)
        return self.fast_exchange(bytes(wire), size)

    def fast_echo(self) -> None:
        sample = bytes(((i * 37 + i // 19) & 0xFF) for i in range(512))
        for size in (48, 64, 112, 512):
            out = self.aes_exchange(sample[:size], b"\x00" * 16, payload_fast_aes(size, False))
            if out != sample[:size]:
                raise RepriseError(f"Echo mismatch for {size + 16}-byte reply")

    def verify_fast_rom_windows(self) -> None:
        h = hashlib.sha256()
        for start, size in FAST_ROM_WINDOWS:
            for offset in range(start, start + size, 64):
                h.update(self.execute(payload_memory_read(0x20000000 + offset)))
        digest = h.hexdigest()
        if digest != FAST_ROM_WINDOWS_SHA256:
            raise RepriseError(
                f"Unsupported BootROM fast-reply routines (got {digest}); stopped safely"
            )

    def dump_bootrom(self, log: Callable[[str], None]) -> bytes:
        log("Fingerprinting S5L8702 BootROM fast-reply windows...")
        self.verify_fast_rom_windows()
        log("Running fast-echo self-test (64/80/128/528 B)...")
        self.fast_echo()
        log("Reading 64 KiB BootROM in 512-byte chunks...")
        out = bytearray()
        for offset in range(0, BOOTROM_SIZE, 512):
            wire = b"\x00" * PREFIX_SIZE + payload_fast_bootrom(offset)
            out.extend(self.reply(wire, 512))
        rom = bytes(out)
        digest = hashlib.sha256(rom).hexdigest()
        log(f"BootROM SHA-256: {digest}")
        if digest != SUPPORTED_BOOTROM_SHA256:
            raise RepriseError(f"Unexpected BootROM SHA-256: {digest}")
        return rom

    def read_memory(self, address: int, size: int) -> bytes:
        if size <= 0 or size > 65536 or address + size > (1 << 32):
            raise RepriseError("Invalid memory read range")
        out = bytearray()
        while len(out) < size:
            n = min(512, size - len(out))
            wire = b"\x00" * PREFIX_SIZE + payload_fast_memory(address + len(out), n)
            out.extend(self.reply(wire, n))
        self.rom_clean()
        return bytes(out)

    def wait_image_state(self, manifest: bool, deadline: float) -> None:
        while True:
            if time.monotonic() >= deadline:
                raise RepriseError("Helper launch timed out")
            st = self.transport.read(0xA1, 3, 0, 0, 6)
            _exact("DFU GETSTATUS", len(st), 6)
            if st[0] != 0:
                raise RepriseError(f"DFU image error {st[0]}")
            state = st[4]
            if state == (7 if manifest else 5):
                return
            if manifest and state not in (6, 4):
                raise RepriseError(f"Unexpected DFU manifest state {state}")
            if not manifest and state not in (3, 4):
                raise RepriseError(f"Unexpected DFU download state {state}")
            poll_ms = st[1] | (st[2] << 8) | (st[3] << 16)
            time.sleep(max(1, min(poll_ms, 100)) / 1000.0)

    def download_image(self, image: bytes, log: Callable[[str], None]) -> None:
        data = image + struct.pack("<I", image_crc(image))
        deadline = time.monotonic() + 30.0
        for block, off in enumerate(range(0, len(data), 1024)):
            chunk = data[off : off + 1024]
            n = self.transport.write(0x21, 1, block, 0, chunk)
            _exact("Helper image download", n, len(chunk))
            self.wait_image_state(False, deadline)
        final_block = (len(data) + 1023) // 1024
        n = self.transport.write(0x21, 1, final_block, 0, b"")
        _exact("Helper manifest", n, 0)
        try:
            self.wait_image_state(True, time.monotonic() + 10.0)
        except UsbError as exc:
            if exc.kind in ("timeout", "no_device"):
                log(f"Helper manifest triggered re-enumeration ({exc.kind})")
                return
            raise

    def launch_image(self, image: bytes, log: Callable[[str], None]) -> None:
        self.execute(payload_image_hook())
        desc = self.transport.read(0x80, 6, 0x0302, 0, 255)
        expected = bytes([20, 3]) + "haxed dfu".encode("utf-16-le")
        if len(desc) < len(expected) or desc[: len(expected)] != expected:
            raise RepriseError("IMG1 launch hook descriptor mismatch ('haxed dfu' not seen)")
        log("IMG1 launch hook verified ('haxed dfu'); downloading helper image...")
        self.rom_clean()
        self.download_image(image, log)

    def restart(self) -> None:
        if self.state() != 2:
            raise RepriseError("Restart requires checked dfuIDLE")
        self.rom_clean()
        wire = b"Z" * PREFIX_SIZE + payload_restart()
        n = self.transport.write(0x21, 1, 0, 0, wire)
        _exact("Restart payload download", n, len(wire))
        self.rom_clean()
        init = self.transport.read(0xA1, 2, 0, 0, 64)
        _exact("Restart initial upload", len(init), 64)
        try:
            self.transport.read(0xA0, 0xFE, 0xEAFF, 6, 64)
        except UsbError as exc:
            if exc.kind in ("no_device", "pipe", "timeout", "io"):
                return
            raise
        raise RepriseError(
            "Restart payload returned unexpectedly; restart manually with Menu + Center"
        )


# ---------------------------------------------------------------------------
# DFU Session & Helper Bulk Transport (port of usb.rs + upload/transport.rs)
# ---------------------------------------------------------------------------


class DfuSession:
    def __init__(self, info: DeviceInfo, transport) -> None:
        self.info = info
        self.transport = transport
        self.dfu = Dfu(transport)

    def close(self) -> None:
        self.transport.close()


def open_dfu_session(
    expected_port: Optional[tuple[int, tuple[int, ...]]] = None,
) -> DfuSession:
    candidates = discover_apple_devices()
    dfu_devs = [(d, i) for d, i in candidates if i.dfu_candidate]
    if expected_port is not None:
        exp_bus, exp_ports = expected_port
        dfu_devs = [
            (d, i)
            for d, i in dfu_devs
            if i.bus == exp_bus and i.port_path == exp_ports and len(i.port_path) > 0
        ]
    if len(dfu_devs) != 1:
        raise RepriseError(
            f"Expected 1 iPod in BootROM DFU (05ac:1223), found {len(dfu_devs)}"
        )
    dev, info = dfu_devs[0]

    # Try libusb first (same order as usb.rs::Session::open)
    libusb_err: Optional[Exception] = None
    try:
        import usb.util

        cfg = dev.get_active_configuration()
        is_dfu = any(
            intf.bInterfaceNumber == 0
            and intf.bAlternateSetting == 0
            and intf.bInterfaceClass == 0xFE
            and intf.bInterfaceSubClass == 1
            and intf.bInterfaceProtocol == 2
            for intf in cfg
        )
        if not is_dfu:
            raise RepriseError("Expected BootROM DFU interface 0, alternate setting 0")
        usb.util.claim_interface(dev, 0)
        return DfuSession(info, LibusbDfuTransport(dev))
    except Exception as exc:
        libusb_err = exc

    # Fallback to Windows Apple DFU driver (\PIPE0)
    if sys.platform == "win32":
        all_dfu_count = sum(1 for _, i in candidates if i.dfu_candidate)
        apple = AppleDfuTransport.open(all_dfu_count)
        if apple is not None:
            return DfuSession(info, apple)

    raise RepriseError(
        f"Failed to open BootROM DFU device via libusb ({libusb_err}) "
        f"and Apple DFU driver was not found."
    )


class BulkSession:
    TIMEOUT_MS = 15000

    def __init__(self, dev, endpoint: int) -> None:
        self._dev = dev
        self.endpoint = endpoint

    def close(self) -> None:
        try:
            import usb.util

            usb.util.release_interface(self._dev, 0)
            usb.util.dispose_resources(self._dev)
        except Exception:
            pass

    def status(self, nonce: bytes, size: int) -> HelperStatus:
        try:
            raw = bytes(
                self._dev.ctrl_transfer(
                    0xA1, REQ_STATUS, 0, 0, RESULT_SIZE, timeout=self.TIMEOUT_MS
                )
            )
        except Exception as exc:
            raise _classify_usb_error("upload status", exc) from exc
        return HelperStatus.parse(raw, nonce, size)

    def command(self, req: int, nonce: bytes) -> None:
        try:
            n = int(
                self._dev.ctrl_transfer(
                    0x21, req, 0, 0, nonce, timeout=self.TIMEOUT_MS
                )
            )
        except Exception as exc:
            raise _classify_usb_error("upload command", exc) from exc
        _exact("Upload command", n, 16)

    def next_file(self, payload: bytes) -> None:
        try:
            n = int(
                self._dev.ctrl_transfer(
                    0x21, REQ_NEXT, 0, 0, payload, timeout=self.TIMEOUT_MS
                )
            )
        except Exception as exc:
            raise _classify_usb_error("next file", exc) from exc
        _exact("Next file", n, CONFIG_SIZE)

    def send(self, data: bytes) -> int:
        try:
            return int(self._dev.write(self.endpoint, data, timeout=self.TIMEOUT_MS))
        except Exception as exc:
            raise _classify_usb_error("file upload", exc) from exc

    def diagnostics(self, directory: Optional[Path], log: Callable[[str], None]) -> None:
        try:
            raw = bytes(
                self._dev.ctrl_transfer(
                    0xA1, REQ_DIAGNOSTICS, 0, 0, DIAGNOSTICS_SIZE, timeout=self.TIMEOUT_MS
                )
            )
            log_storage_diagnostics(raw, log)
        except Exception as exc:
            log(f"Storage diagnostics unavailable: {exc}")
        try:
            hdr = bytes(
                self._dev.ctrl_transfer(
                    0xA1, REQ_PROBE, 0, 0, PROBE_SIZE, timeout=self.TIMEOUT_MS
                )
            )
            count = log_storage_probe(hdr, log)
            for idx in range(count):
                raw = bytes(
                    self._dev.ctrl_transfer(
                        0xA1, REQ_ATTEMPT, idx, 0, ATTEMPT_SIZE, timeout=self.TIMEOUT_MS
                    )
                )
                try:
                    log_storage_attempt(raw, idx, directory, log)
                except Exception as exc:
                    log(f"Storage attempt {idx}: {exc}")
        except Exception as exc:
            log(f"Extended storage diagnostics unavailable: {exc}")


def open_bulk_helper(
    info: DeviceInfo, usb_id: UsbIdentity, log: Callable[[str], None], timeout_s: float = 90.0
) -> BulkSession:
    usb_core, usb_util, backend = _get_usb_modules()
    deadline = time.monotonic() + timeout_s
    last_err: Optional[str] = None
    appeared = False
    log(
        f"Waiting up to {int(timeout_s)}s for helper "
        f"{usb_id.vendor_id:04x}:{usb_id.product_id:04x} on bus {info.bus}, port {list(info.port_path)}"
    )
    while True:
        devs = (
            usb_core.find(
                find_all=True,
                idVendor=usb_id.vendor_id,
                idProduct=usb_id.product_id,
                backend=backend,
            )
            or []
        )
        for dev in devs:
            bus = int(dev.bus)
            ports = _port_path(dev)
            if info.port_path and (bus != info.bus or ports != info.port_path):
                continue
            if not appeared:
                log(
                    f"Helper {usb_id.vendor_id:04x}:{usb_id.product_id:04x} appeared "
                    f"on bus {bus}, port {list(ports)}"
                )
                appeared = True
            try:
                cfg = dev.get_active_configuration()
            except Exception as exc:
                err = _classify_usb_error("upload configuration", exc)
                if sys.platform == "win32" and err.kind in (
                    "not_supported",
                    "no_device",
                    "access",
                    "io",
                    "not_found",
                ):
                    if str(err) != last_err:
                        log(f"Helper configuration pending WinUSB binding: {err}")
                        last_err = str(err)
                    continue
                raise err from exc

            target_ep = None
            for intf in cfg:
                if (
                    intf.bInterfaceNumber == 0
                    and intf.bAlternateSetting == 0
                    and intf.bInterfaceClass == 0xFF
                    and intf.bInterfaceSubClass == 0x52
                    and intf.bInterfaceProtocol == 2
                    and intf.bNumEndpoints == 1
                ):
                    ep = list(intf)[0]
                    is_out = usb_util.endpoint_direction(ep.bEndpointAddress) == usb_util.ENDPOINT_OUT
                    is_bulk = usb_util.endpoint_type(ep.bmAttributes) == usb_util.ENDPOINT_TYPE_BULK
                    if is_out and is_bulk:
                        target_ep = int(ep.bEndpointAddress)
                        break
            if target_ep is None:
                raise RepriseError("Unexpected upload helper USB interface/endpoint")

            try:
                usb_util.claim_interface(dev, 0)
            except Exception as exc:
                err = _classify_usb_error("upload open/claim", exc)
                if sys.platform == "win32" and err.kind in (
                    "not_supported",
                    "no_device",
                    "access",
                    "io",
                    "not_found",
                ):
                    if str(err) != last_err:
                        log(f"Helper WinUSB claim pending: {err}")
                        last_err = str(err)
                    continue
                raise err from exc

            log(f"Helper USB interface opened; bulk OUT endpoint {target_ep:#04x}")
            return BulkSession(dev, target_ep)

        if time.monotonic() >= deadline:
            if last_err:
                raise RepriseError(
                    f"Upload helper {usb_id.vendor_id:04x}:{usb_id.product_id:04x} appeared, "
                    f"but Windows could not open its WinUSB interface: {last_err}"
                )
            raise RepriseError(
                f"Upload helper {usb_id.vendor_id:04x}:{usb_id.product_id:04x} did not enumerate "
                f"within {int(timeout_s)}s"
            )
        time.sleep(0.1)


def wait_for_dfu_return(
    info: DeviceInfo, nonce: bytes, log: Callable[[str], None], timeout_s: float = 45.0
) -> tuple[DfuSession, bytes]:
    deadline = time.monotonic() + timeout_s
    log(f"Waiting up to {int(timeout_s)}s for nonce-verified DFU return...")
    expected_port = (info.bus, info.port_path) if info.port_path else None
    while True:
        try:
            sess = open_dfu_session(expected_port=expected_port)
        except Exception:
            sess = None
        if sess is not None:
            try:
                if sess.dfu.state() != 2:
                    sess.close()
                    raise RepriseError("Returned device is not DFU idle")
                record = sess.dfu.execute(payload_memory_read(RETURN_RECORD_ADDR))
                if (
                    _u32(record, 0) == 0x44505231
                    and _u32(record, 4) == 1
                    and record[32:48] == nonce
                    and _u32(record, 48) == 1
                ):
                    sess.dfu.idle()
                    return sess, record
                # Original pre-launch DFU enumeration still visible; keep polling
                sess.dfu.idle()
                sess.close()
            except Exception:
                sess.close()
        if time.monotonic() >= deadline:
            raise RepriseError("DFU return timed out; re-enter DFU before another upload")
        time.sleep(0.1)


def log_return_record(record: bytes, log: Callable[[str], None]) -> None:
    sectors = _u32(record, 20) | (_u32(record, 24) << 32)
    log(
        f"DFU return: phase={_u32(record, 8)}, storage rc={_i32(record, 12)}, "
        f"sector size={_u32(record, 16)} bytes, sectors={sectors}, battery={_u32(record, 28)} mV"
    )


def check_return_record(record: bytes) -> None:
    phase = _u32(record, 8)
    rc = _i32(record, 12)
    if phase == 4 and rc == 0:
        return
    if phase == 4 and rc < 0:
        raise RepriseError(f"Helper failed during DFU return: {helper_error_msg(rc, 0)}")
    raise RepriseError(f"Helper storage return failed: phase={phase}, rc={rc}")


# ---------------------------------------------------------------------------
# High-Level Workflows: Inspect Storage & Upload Files
# ---------------------------------------------------------------------------


def _obtain_bootrom(
    sess: DfuSession, cache_path: Optional[Path], use_cache: bool, log: Callable[[str], None]
) -> bytes:
    if use_cache and cache_path is not None and cache_path.exists():
        rom = cache_path.read_bytes()
        if len(rom) == BOOTROM_SIZE and hashlib.sha256(rom).hexdigest() == SUPPORTED_BOOTROM_SHA256:
            log(f"Using verified cached BootROM: {cache_path}")
            # Still verify fast ROM windows live before launching helper!
            sess.dfu.verify_fast_rom_windows()
            return rom
        log("Cached BootROM invalid/mismatched; dumping live from device instead...")
    rom = sess.dfu.dump_bootrom(log)
    if cache_path is not None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_bytes(rom)
        log(f"Saved verified BootROM cache to {cache_path}")
    return rom


def run_inspect_storage(
    helper: UploadHelper,
    required_bytes: int,
    bootrom_cache: Optional[Path],
    use_cache: bool,
    diag_dir: Optional[Path],
    restart_after: bool,
    log: Callable[[str], None],
) -> None:
    helper.validate_platform()
    if not helper.storage_inspection:
        raise RepriseError("Helper does not support storage inspection")
    sess = open_dfu_session()
    try:
        log(f"Opened DFU via {sess.transport.backend_name} (bus={sess.info.bus}, port={list(sess.info.port_path)})")
        sess.dfu.idle()
        rom = _obtain_bootrom(sess, bootrom_cache, use_cache, log)
        sess.dfu.idle()
        nonce = secrets.token_bytes(16)
        log(f"Session nonce: {nonce.hex()}")
        image = helper.prepare_storage(rom, nonce, required_bytes, mode=2)
        info = sess.info
        sess.dfu.launch_image(image, log)
    finally:
        sess.close()

    outcome_status: Optional[HelperStatus] = None
    outcome_err: Optional[Exception] = None
    try:
        bulk = open_bulk_helper(info, helper.usb, log)
        try:
            st = None
            try:
                st = bulk.status(nonce, required_bytes)
            except Exception as exc:
                outcome_err = exc
            save_dir = None if (st is not None and st.state == STATE_COMPLETE and st.rc == 0) else diag_dir
            bulk.diagnostics(save_dir, log)
            acknowledged = False
            try:
                if outcome_err is not None:
                    raise outcome_err
                assert st is not None
                log(st.summary())
                if st.state != STATE_COMPLETE:
                    raise RepriseError(f"Storage inspection did not complete: state={st.state}")
                if st.rc != 0:
                    raise RepriseError(helper_error_msg(st.rc, st.errno))
                bulk.command(REQ_ACKNOWLEDGE, nonce)
                acknowledged = True
                outcome_status = st
            except Exception as exc:
                outcome_err = exc
                if not acknowledged:
                    try:
                        bulk.command(REQ_CANCEL, nonce)
                        log("Helper cancellation sent; waiting for DFU return")
                    except Exception as c_exc:
                        log(f"Helper cancellation failed: {c_exc}")
        finally:
            bulk.close()
    except Exception as exc:
        outcome_err = exc

    ret_sess, record = wait_for_dfu_return(info, nonce, log)
    try:
        log_return_record(record, log)
        if outcome_err is not None:
            raise outcome_err
        check_return_record(record)
        assert outcome_status is not None
        mem_status = HelperStatus.parse(
            ret_sess.dfu.read_memory(RESULT_ADDR, RESULT_SIZE), nonce, required_bytes
        )
        if mem_status != outcome_status:
            raise RepriseError("Storage result changed during DFU return")
        stor = ret_sess.dfu.read_memory(STORAGE_RESULT_ADDR, 32)
        first_sec = _u64(stor, 0)
        end_sec = _u64(stor, 8)
        free_bytes = _u64(stor, 16)
        sec_bytes = _u32(stor, 24)
        flags = _u32(stor, 28)
        log(
            f"STORAGE REPORT: sectors=[{first_sec}..{end_sec}], sector_bytes={sec_bytes}, "
            f"free={free_bytes:,} B ({free_bytes / (1024 * 1024):.1f} MiB), "
            f"companion_exists={bool(flags & 1)}, osos_exists={bool(flags & 2)}"
        )
        ret_sess.dfu.idle()
        if restart_after:
            log("Triggering watchdog restart...")
            ret_sess.dfu.restart()
            log("Restart command sent!")
    finally:
        ret_sess.close()


def run_upload_files(
    helper: UploadHelper,
    items: list[tuple[Path, str]],
    overwrite: bool,
    bootrom_cache: Optional[Path],
    use_cache: bool,
    restart_after: bool,
    log: Callable[[str], None],
) -> None:
    helper.validate_platform()
    if not items:
        raise RepriseError("No files specified for upload")
    if len(items) > 1 and not helper.batch_upload:
        raise RepriseError("This bundle's upload helper supports only one file per launch")

    prepared_files: list[tuple[Path, str, int, bytes]] = []
    for local_path, remote_path in items:
        validate_destination(remote_path)
        if not local_path.is_file():
            raise RepriseError(f"Local file not found: {local_path}")
        size = local_path.stat().st_size
        if size > MAX_UPLOAD_SIZE:
            raise RepriseError(f"File exceeds 2 GiB limit: {local_path}")
        h = hashlib.sha256()
        with local_path.open("rb") as f:
            while True:
                chunk = f.read(CHUNK_SIZE)
                if not chunk:
                    break
                h.update(chunk)
        sha = h.digest()
        log(f"Prepared {local_path.name} ({size:,} B, sha256={sha.hex()}) -> {remote_path}")
        prepared_files.append((local_path, remote_path, size, sha))

    sess = open_dfu_session()
    try:
        log(f"Opened DFU via {sess.transport.backend_name} (bus={sess.info.bus}, port={list(sess.info.port_path)})")
        sess.dfu.idle()
        rom = _obtain_bootrom(sess, bootrom_cache, use_cache, log)
        sess.dfu.idle()
        nonce = secrets.token_bytes(16)
        log(f"Session nonce: {nonce.hex()}")
        _, dest0, size0, sha0 = prepared_files[0]
        more0 = helper.hfs_batches and more_files(0, len(prepared_files))
        image = helper.prepare_upload(rom, nonce, size0, sha0, dest0, overwrite, more0)
        info = sess.info
        sess.dfu.launch_image(image, log)
    finally:
        sess.close()

    last_status: Optional[HelperStatus] = None
    transfer_err: Optional[Exception] = None
    try:
        bulk = open_bulk_helper(info, helper.usb, log)
        try:
            bulk.diagnostics(None, log)
            try:
                for idx, (local_path, remote_path, size, sha) in enumerate(prepared_files):
                    more = helper.hfs_batches and more_files(idx, len(prepared_files))
                    t0 = time.monotonic()
                    if idx > 0:
                        bulk.next_file(
                            next_payload(nonce, size, sha, remote_path, overwrite, more)
                        )
                    ready = bulk.status(nonce, size)
                    if ready.rc != 0:
                        raise RepriseError(helper_error_msg(ready.rc, ready.errno))
                    if (
                        ready.state != STATE_READY
                        or ready.received != 0
                        or ready.endpoint != bulk.endpoint
                    ):
                        raise RepriseError(f"Upload helper not ready: {ready.summary()}")
                    log(f"[{idx + 1}/{len(prepared_files)}] Streaming {local_path.name} -> {remote_path}...")
                    bulk.command(REQ_START, nonce)
                    sent = 0
                    last_pct = -1
                    with local_path.open("rb") as f:
                        while sent < size:
                            count = min(CHUNK_SIZE, size - sent)
                            raw = f.read(count)
                            if len(raw) != count:
                                raise RepriseError("Local file shrank during transfer")
                            wire_size = ((count + 511) // 512) * 512
                            wire = raw if wire_size == count else raw + b"\x00" * (wire_size - count)
                            n = bulk.send(wire)
                            _exact("File upload", n, wire_size)
                            sent += count
                            pct = int(sent * 100 // max(1, size))
                            if pct >= last_pct + 10 or sent == size:
                                log(f"  uploaded {sent:,} / {size:,} B ({pct}%)")
                                last_pct = pct
                        if f.read(1):
                            raise RepriseError("Local file grew during transfer")

                    last_tuple = (0, 0, 0)
                    deadline = time.monotonic() + 30.0
                    while True:
                        st = bulk.status(nonce, size)
                        now_tuple = (st.state, st.written, st.verified)
                        if now_tuple != last_tuple:
                            deadline = time.monotonic() + 30.0
                            last_tuple = now_tuple
                        if st.state == STATE_COMPLETE:
                            st.verify_complete(sha, remote_path)
                            elapsed = time.monotonic() - t0
                            log(
                                f"  VERIFIED on device! {size:,} B in {elapsed:.2f}s "
                                f"({size / max(elapsed, 0.001) / (1024 * 1024):.2f} MiB/s)"
                            )
                            last_status = st
                            break
                        if time.monotonic() >= deadline:
                            raise RepriseError(f"Upload progress timed out ({st.summary()})")
                        time.sleep(0.02)

                bulk.command(REQ_ACKNOWLEDGE, nonce)
                log("Sent ACKNOWLEDGE to upload helper.")
            except Exception as exc:
                transfer_err = exc
                log(f"File transfer failed: {exc}")
                try:
                    bulk.command(REQ_CANCEL, nonce)
                    log("Sent CANCEL to upload helper.")
                except Exception as c_exc:
                    log(f"Helper cancellation failed: {c_exc}")
        finally:
            bulk.close()
    except Exception as exc:
        transfer_err = exc

    ret_sess, record = wait_for_dfu_return(info, nonce, log)
    try:
        log_return_record(record, log)
        if transfer_err is not None:
            ret_sess.dfu.idle()
            raise transfer_err
        check_return_record(record)
        assert last_status is not None
        last_size = prepared_files[-1][2]
        mem_status = HelperStatus.parse(
            ret_sess.dfu.read_memory(RESULT_ADDR, RESULT_SIZE), nonce, last_size
        )
        if mem_status != last_status:
            raise RepriseError("Upload result changed during DFU return")
        ret_sess.dfu.idle()
        log("DFU return record + in-memory status verified; DFU is clean (dfuIDLE).")
        if restart_after:
            log("Sending Rockbox piezo tones + watchdog restart...")
            ret_sess.dfu.restart()
            log("Restart triggered! iPod is booting.")
    finally:
        ret_sess.close()


# ---------------------------------------------------------------------------
# Offline Self-Test
# ---------------------------------------------------------------------------


def run_offline_test(bundle_zip: Path, log: Callable[[str], None]) -> None:
    log("=== Offline Self-Test ===")

    # 1. Verify image_crc matches bit-by-bit dfu.rs implementation
    def slow_crc(data: bytes) -> int:
        crc = 0xFFFFFFFF
        for b in data:
            crc ^= b
            for _ in range(8):
                crc = (crc >> 1) ^ (0xEDB88320 if (crc & 1) else 0)
        return crc

    for sample in (b"", b"hello", b"87021.0\x02" + bytes(range(256))):
        assert image_crc(sample) == slow_crc(sample), "image_crc mismatch!"
    log("[OK] image_crc matches dfu.rs bit-by-bit")

    # 2. Verify all ARM payloads assemble cleanly and stay within 0x400 buffer
    p_mem = payload_memory_read(0x20000400)
    p_rom = payload_fast_bootrom(0x0000)
    p_fmem = payload_fast_memory(RESULT_ADDR, RESULT_SIZE)
    p_aes_echo = payload_fast_aes(512, False)
    p_aes_dec = payload_fast_aes(512, True)
    p_hook = payload_image_hook()
    p_rst = payload_restart()
    for name, p in (
        ("memory_read", p_mem),
        ("fast_bootrom", p_rom),
        ("fast_memory", p_fmem),
        ("fast_aes(echo)", p_aes_echo),
        ("fast_aes(dec)", p_aes_dec),
        ("image_hook", p_hook),
        ("restart", p_rst),
    ):
        assert len(p) % 4 == 0 and PREFIX_SIZE + len(p) <= 0x400, f"{name} bad size {len(p)}"
    log(
        f"[OK] ARM payloads assembled: mem={len(p_mem)}B, rom={len(p_rom)}B, "
        f"fmem={len(p_fmem)}B, echo={len(p_aes_echo)}B, dec={len(p_aes_dec)}B, "
        f"hook={len(p_hook)}B, restart={len(p_rst)}B"
    )

    # 3. Verify apple_packet encoding
    pkt = apple_make_packet(0xA0, 0xFE, 0xEAFF, 6, 528)
    assert bytes(pkt[:8]) == bytes([0xA0, 0xFE, 0xFF, 0xEA, 6, 0, 0x10, 2])
    assert len(pkt) == 536
    assert apple_payload_length(9, 6) == 1
    assert apple_payload_length(8, 0) == 0
    log("[OK] Apple PIPE0 packet framing verified")

    # 4. Verify Win32 ctypes struct layout and SetupAPI call on Windows
    if sys.platform == "win32":
        expected_sp = 32 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
        actual_sp = ctypes.sizeof(SP_DEVICE_INTERFACE_DATA)
        assert actual_sp == expected_sp, f"SP_DEVICE_INTERFACE_DATA size {actual_sp} != {expected_sp}"
        paths = list_apple_dfu_paths()
        log(
            f"[OK] Win32 SetupAPI OK (SP_DEVICE_INTERFACE_DATA={actual_sp}B, "
            f"DETAIL_CBSIZE={DETAIL_DATA_CBSIZE}B, current DFU paths={len(paths)})"
        )

    # 5. Verify pyusb + libusb_package discovery works
    devs = discover_apple_devices()
    log(f"[OK] libusb discovery OK (Apple devices visible: {len(devs)})")
    for _, info in devs:
        log(
            f"     {info.vendor_id:04x}:{info.product_id:04x} bus={info.bus} "
            f"addr={info.address} port={list(info.port_path)} -> {info.mode}"
        )

    # 6. Verify UploadHelper loads & validates from bundle ZIP
    helper = UploadHelper.from_zip(bundle_zip)
    helper.validate_platform()
    log(
        f"[OK] UploadHelper loaded from {bundle_zip.name}: "
        f"image={len(helper.image)}B, usb={helper.usb.vendor_id:04x}:{helper.usb.product_id:04x} "
        f"(winusb={helper.usb.winusb}), nonce@{helper.nonce_offset:#x}, "
        f"config@{helper.config_offset:#x}, cold_init@{helper.cold_init_offset:#x}, "
        f"inspect={helper.storage_inspection}, batch={helper.batch_upload}"
    )

    # 7. Verify relocate_cold_init on a synthetic BootROM with LDR PC-relative + branch
    synth_rom = bytearray(BOOTROM_SIZE)
    struct.pack_into("<I", synth_rom, ROM_START, 0xE59F0010)  # ldr r0, [pc, #0x10]
    struct.pack_into("<I", synth_rom, ROM_START + 8 + 0x10, 0xDEADBEEF)
    struct.pack_into("<I", synth_rom, ROM_START + 4, 0xEA000000)  # b +8 (within ROM_START..ROM_END)
    reloc = relocate_cold_init(bytes(synth_rom))
    assert len(reloc) == COLD_INIT_SIZE
    code_size = ROM_END - ROM_START
    pool_off = code_size + 4
    assert _u32(reloc, 0) == (0xE59F0000 | (pool_off - 0 - 8))
    assert _u32(reloc, pool_off) == 0xDEADBEEF
    assert _u32(reloc, code_size) == (0xEA000000 | ((COLD_INIT_SIZE - code_size - 8) // 4))
    log("[OK] relocate_cold_init literal pool & skip branch verified")

    # 8. Verify Status.parse + verify_complete round-trip
    nonce = b"\x11" * 16
    sha = hashlib.sha256(b"test-firmware").digest()
    dest = "/Reprise/Firmware/reprise.bin"
    raw = bytearray(RESULT_SIZE)
    struct.pack_into("<II", raw, 0, 0x55504C32, 2)
    raw[8:24] = nonce
    struct.pack_into("<IIIIIIIIII", raw, 24, STATE_COMPLETE, 0, 1234, 1234, 1234, 1234, 2, 1, 0, 0)
    raw[64:96] = sha
    raw[96:128] = sha
    raw[128 : 128 + len(dest)] = dest.encode("ascii")
    st = HelperStatus.parse(bytes(raw), nonce, 1234)
    st.verify_complete(sha, dest)
    log("[OK] HelperStatus parse & complete verification passed")
    log("=== ALL OFFLINE SELF-TESTS PASSED ===")


# ---------------------------------------------------------------------------
# CLI Entry Point
# ---------------------------------------------------------------------------


def _parse_upload_spec(spec: str) -> tuple[Path, str]:
    # Support Windows paths like C:\Users\...\reprise_v1.bin:/Reprise/Firmware/reprise.bin
    idx = spec.rfind(":/")
    if idx <= 0:
        raise argparse.ArgumentTypeError(
            f"Upload spec must be LOCAL_PATH:/REMOTE/PATH (got {spec!r})"
        )
    return Path(spec[:idx]), spec[idx + 1 :]


def main(argv: Optional[list[str]] = None) -> int:
    default_dir = Path(r"C:\Users\user\RepriseOS-Prep")
    parser = argparse.ArgumentParser(
        description="Standalone RepriseOS DFU upload helper tool (Python port of reprise-device)."
    )
    parser.add_argument(
        "--bundle",
        type=Path,
        default=default_dir / "repriseos-classic-v0.5.5.zip",
        help="Path to repriseos-classic-v0.5.5.zip bundle",
    )
    parser.add_argument(
        "--bootrom-cache",
        type=Path,
        default=default_dir / "bootrom_s5l8702.bin",
        help="Path to cache/load the verified 64 KiB S5L8702 BootROM",
    )
    parser.add_argument(
        "--use-bootrom-cache",
        action="store_true",
        help="Reuse verified cached BootROM (still fingerprints fast ROM windows live)",
    )
    parser.add_argument(
        "--offline-test",
        action="store_true",
        help="Run offline self-tests without requiring DFU",
    )
    parser.add_argument(
        "--discover",
        action="store_true",
        help="List connected Apple USB devices and Apple DFU SetupAPI paths",
    )
    parser.add_argument(
        "--inspect",
        nargs="?",
        const=0,
        type=int,
        metavar="REQUIRED_BYTES",
        help="Run storage inspection (mode=2) and print ATA/FAT32 diagnostics",
    )
    parser.add_argument(
        "--upload",
        action="append",
        type=_parse_upload_spec,
        metavar="LOCAL:/REMOTE",
        help="Upload LOCAL file to /REMOTE on the iPod data partition (repeatable)",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Allow replacing existing destination files (mode=1)",
    )
    parser.add_argument(
        "--diag-dir",
        type=Path,
        default=None,
        help="Optional directory to save raw sector reads on failed storage inspection",
    )
    parser.add_argument(
        "--restart",
        action="store_true",
        help="Play Rockbox tones and trigger watchdog restart after DFU return",
    )

    args = parser.parse_args(argv)

    def log(msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        print(f"[{ts}] {msg}", flush=True)

    if args.offline_test:
        run_offline_test(args.bundle, log)
        return 0

    if args.discover:
        devs = discover_apple_devices()
        log(f"libusb Apple devices: {len(devs)}")
        for _, info in devs:
            log(
                f"  {info.vendor_id:04x}:{info.product_id:04x} bus={info.bus} "
                f"addr={info.address} port={list(info.port_path)} dfu={info.dfu_candidate} -> {info.mode}"
            )
        if sys.platform == "win32":
            paths = list_apple_dfu_paths()
            log(f"Windows Apple DFU SetupAPI paths: {len(paths)}")
            for p in paths:
                log(f"  {p}")
        return 0

    if args.inspect is None and not args.upload:
        parser.print_help()
        return 2

    helper = UploadHelper.from_zip(args.bundle)
    log(
        f"Loaded helper from {args.bundle.name} "
        f"(usb={helper.usb.vendor_id:04x}:{helper.usb.product_id:04x}, winusb={helper.usb.winusb})"
    )

    if args.inspect is not None:
        run_inspect_storage(
            helper=helper,
            required_bytes=args.inspect,
            bootrom_cache=args.bootrom_cache,
            use_cache=args.use_bootrom_cache,
            diag_dir=args.diag_dir,
            restart_after=args.restart and not args.upload,
            log=log,
        )

    if args.upload:
        run_upload_files(
            helper=helper,
            items=args.upload,
            overwrite=args.overwrite,
            bootrom_cache=args.bootrom_cache,
            use_cache=args.use_bootrom_cache,
            restart_after=args.restart,
            log=log,
        )

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

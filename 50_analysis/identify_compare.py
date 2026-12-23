#!/usr/bin/env python3
"""Word-by-word comparison of two ATA IDENTIFY DEVICE dumps.

Inputs are Rockbox debug-menu dumps (/identify_info.bin), which Rockbox writes
with every 16-bit word byte-swapped to big-endian (apps/debug_menu.c,
dbg_identify_info: swap16 on little-endian targets), so the model string reads
naturally in a hex dump.

    identify_compare.py [--out DIR]

Writes:
  out/identify_words.tsv     all 256 words, both drives, diff flag, meaning
  out/identify_decoded.md    decoded fields side by side (+ Toshiba MK1634GAL
                             column from public data sheets, NOT a dump)
  out/identify_commands.md   which ATA commands / SET FEATURES sub-commands each
                             IDENTIFY image says the drive implements
"""
import argparse
import pathlib
import struct

BASE = pathlib.Path(__file__).resolve().parent.parent
DRIVES = {
    "Hitachi": BASE / "10_hitachi/ata/identify_info.bin",
    "iFlash": BASE / "20_iflash/ata/identify_info.bin",
}


def load(path):
    raw = path.read_bytes()
    assert len(raw) == 512, path
    return list(struct.unpack(">256H", raw))


def ata_string(w, a, b):
    s = b"".join(struct.pack(">H", x) for x in w[a:b + 1])
    return s.decode("ascii", "replace").strip()


def checksum_state(w):
    """Word 255: low byte 0xA5 signature, high byte = two's-complement sum."""
    if (w[255] & 0xFF) != 0xA5:
        return "no signature (w255 low byte 0x%02x != 0xA5)" % (w[255] & 0xFF)
    total = 0
    for x in w:
        total += (x & 0xFF) + (x >> 8)
    return "valid" if total % 256 == 0 else "INVALID (sum mod 256 = 0x%02x)" % (total % 256)


def bits(v, names):
    out = []
    for b, n in names.items():
        if v & (1 << b):
            out.append(n)
    return ", ".join(out) if out else "-"


W0 = {15: "ATAPI(0=ATA)", 7: "removable", 6: "fixed(obsolete)", 2: "response incomplete"}
W49 = {8: "DMA", 9: "LBA", 10: "IORDY can be disabled", 11: "IORDY", 13: "Standby timer std"}
W53 = {0: "w54-58 valid", 1: "w64-70 valid", 2: "w88 valid"}
W82 = {0: "SMART", 1: "Security", 2: "Removable media", 3: "Power mgmt", 4: "PACKET",
       5: "Write cache", 6: "Look-ahead", 7: "Release IRQ", 8: "SERVICE IRQ",
       9: "DEVICE RESET", 10: "HPA", 12: "WRITE BUFFER", 13: "READ BUFFER", 14: "NOP"}
W83 = {0: "DOWNLOAD MICROCODE", 1: "TCQ", 2: "CFA", 3: "APM", 4: "Removable media status",
       5: "PUIS", 6: "SET FEATURES spin-up", 8: "SET MAX security ext", 9: "AAM",
       10: "LBA48", 11: "DCO", 12: "FLUSH CACHE (mandatory)", 13: "FLUSH CACHE EXT"}
W84 = {0: "SMART error log", 1: "SMART self-test", 2: "Media serial no.", 3: "Media Card Pass Through",
       4: "Streaming", 5: "GP logging", 6: "WRITE DMA/MULT FUA EXT", 7: "WRITE DMA QUEUED FUA EXT",
       8: "64-bit WWN", 9: "URG READ STREAM", 10: "URG WRITE STREAM", 13: "IDLE IMMEDIATE w/ UNLOAD"}
W86 = dict(W83)
W86.pop(12)
W86[12] = "FLUSH CACHE"
W87 = dict(W84)
W88 = {i: "UDMA%d supported" % i for i in range(7)}
W88.update({i + 8: "UDMA%d SELECTED" % i for i in range(7)})
W93 = {0: "dev0 jumper(1=yes)", 3: "dev0 passed diag", 6: "dev0 PDIAG", 11: "dev1 PDIAG",
       13: "CBLID- above ViH (80-conductor cable detected)", 14: "must be 1"}
W106 = {12: "logical sector > 256 words", 13: "multiple logical per physical",
        14: "must be 1"}

MEANING = {
    0: "General configuration", 1: "Cylinders (obsolete CHS)", 2: "Specific configuration",
    3: "Heads (obsolete CHS)", 6: "Sectors/track (obsolete CHS)",
    10: "Serial number (10-19)", 20: "Buffer type (retired)", 21: "Buffer size (retired, 512B units)",
    22: "ECC bytes (obsolete)", 23: "Firmware revision (23-26)", 27: "Model number (27-46)",
    47: "READ/WRITE MULTIPLE max sectors", 48: "Trusted computing / reserved",
    49: "Capabilities", 50: "Capabilities 2", 51: "PIO timing mode (obsolete)",
    52: "DMA timing mode (obsolete)", 53: "Field validity", 54: "Current cylinders",
    55: "Current heads", 56: "Current sectors/track", 57: "Current capacity in sectors (57-58)",
    59: "Multiple sector setting", 60: "LBA28 user addressable sectors (60-61)",
    62: "Single-word DMA (obsolete)", 63: "Multiword DMA modes",
    64: "PIO modes supported (bit0=PIO3, bit1=PIO4)", 65: "Min MWDMA cycle time (ns)",
    66: "Recommended MWDMA cycle time (ns)", 67: "Min PIO cycle w/o IORDY (ns)",
    68: "Min PIO cycle with IORDY (ns)", 75: "Queue depth", 76: "SATA capabilities",
    78: "SATA features supported", 79: "SATA features enabled",
    80: "Major version (ATA-n support bits)", 81: "Minor version",
    82: "Command set supported 1", 83: "Command set supported 2",
    84: "Command set/feature supported extension", 85: "Command set enabled 1",
    86: "Command set enabled 2", 87: "Command set/feature default",
    88: "Ultra DMA modes", 89: "Security erase time", 90: "Enhanced security erase time",
    91: "Current APM level", 92: "Master password revision", 93: "Hardware reset result / cable",
    94: "AAM (current/recommended)", 95: "Stream min request size",
    100: "LBA48 user addressable sectors (100-103)", 104: "Streaming PIO transfer time",
    106: "Physical/logical sector size", 107: "Inter-seek delay", 108: "World wide name (108-111)",
    117: "Logical sector size (117-118)", 119: "Supported settings ext", 120: "Enabled settings ext",
    127: "Removable media status notification", 128: "Security status",
    160: "CFA power mode", 168: "Nominal form factor", 169: "DATA SET MANAGEMENT",
    176: "Current media serial number (176-205)", 206: "SCT command transport",
    209: "Alignment of logical in physical", 217: "Nominal media rotation rate",
    222: "Transport major version", 255: "Integrity word (checksum/0xA5)",
}
DECODERS = {0: W0, 49: W49, 53: W53, 82: W82, 83: W83, 84: W84, 85: W82, 86: W86,
            87: W87, 88: W88, 93: W93, 106: W106}
MULTI = {10: 19, 23: 26, 27: 46, 57: 58, 60: 61, 100: 103, 108: 111, 117: 118, 176: 205}

# Toshiba MK1634GAL: public data only (Toshiba brief spec / data sheet,
# MKxx34GAL 8/2010; Toshiba news release 2009-09-10).  No IDENTIFY dump of an
# Apple-firmware MK1634GAL is available to this investigation.
TOSHIBA = {
    "model": "TOSHIBA MK1634GAL (spec sheet)",
    "capacity": "312,581,808 LBA (needs LBA48: > 268,435,455)",
    "sector": "512 B host / 4096 B disk (brief spec: 'Bytes per sector (HOST) 512, (DISK) 4096')",
    "interface": "PATA (ZIF), 100 MB/s = Ultra DMA mode 5",
    "buffer": "8 MB",
    "rpm": "4200",
    "power": "3.3 V +/-5 %; spin-up 1.8 W max, R/W 0.8 W, standby 0.1 W",
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(pathlib.Path(__file__).resolve().parent / "out"))
    args = ap.parse_args()
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    w = {k: load(v) for k, v in DRIVES.items()}
    names = list(w)

    # ---- all 256 words ---------------------------------------------------
    rows = ["word\t" + "\t".join(names) + "\tdiff\tmeaning"]
    covered = set()
    for i in range(256):
        meaning = MEANING.get(i, "")
        if not meaning:
            for a, b in MULTI.items():
                if a < i <= b:
                    meaning = "(cont. of w%d)" % a
        vals = ["0x%04x" % w[n][i] for n in names]
        diff = "*" if len(set(vals)) > 1 else ""
        rows.append("%d\t%s\t%s\t%s" % (i, "\t".join(vals), diff, meaning))
    (out / "identify_words.tsv").write_text("\n".join(rows) + "\n")

    # ---- decoded ------------------------------------------------------------
    md = ["# IDENTIFY DEVICE: decoded comparison", "",
          "Source files: " + ", ".join("%s=`%s`" % (n, DRIVES[n].relative_to(BASE)) for n in names),
          "", "Both dumps were taken by Rockbox **after** its own SET FEATURES sequence, so the",
          "'selected/enabled' bits (w63/w88 high byte, w85-w87, w91) reflect Rockbox's choices,",
          "not the power-on defaults.", "",
          "| item | " + " | ".join(names) + " | Toshiba MK1634GAL (public spec, not a dump) |",
          "|---|" + "---|" * (len(names) + 1)]

    def row(label, f, tosh=""):
        md.append("| %s | %s | %s |" % (label, " | ".join(f(w[n]) for n in names), tosh))

    row("model (w27-46)", lambda x: ata_string(x, 27, 46), TOSHIBA["model"])
    row("firmware (w23-26)", lambda x: ata_string(x, 23, 26))
    row("serial (w10-19)", lambda x: ata_string(x, 10, 19))
    row("w0 general config", lambda x: "0x%04x (%s)" % (x[0], bits(x[0], W0)))
    row("CHS w1/w3/w6", lambda x: "%d/%d/%d" % (x[1], x[3], x[6]))
    row("LBA28 sectors w60-61", lambda x: "{:,}".format(x[60] | x[61] << 16), TOSHIBA["capacity"])
    row("LBA48 sectors w100-103",
        lambda x: "{:,}".format(x[100] | x[101] << 16 | x[102] << 32 | x[103] << 48))
    row("capacity (decimal GB)",
        lambda x: "%.2f GB" % (max(x[60] | x[61] << 16,
                                    x[100] | x[101] << 16 | x[102] << 32) * 512 / 1e9))
    row("w47 multiple max", lambda x: "0x%04x (max %d sectors)" % (x[47], x[47] & 0xff))
    row("w49 capabilities", lambda x: "0x%04x (%s)" % (x[49], bits(x[49], W49)))
    row("w50", lambda x: "0x%04x" % x[50])
    row("w53 validity", lambda x: "0x%04x (%s)" % (x[53], bits(x[53], W53)))
    row("w59 multiple setting", lambda x: "0x%04x (%s)" % (
        x[59], ("valid, %d sectors" % (x[59] & 0xff)) if x[59] & 0x100 else "not set"))
    row("w63 MWDMA", lambda x: "0x%04x (%s)" % (x[63], bits(x[63], {0: "MW0", 1: "MW1", 2: "MW2", 8: "MW0 sel", 9: "MW1 sel", 10: "MW2 sel"})))
    row("w64 PIO", lambda x: "0x%04x (%s)" % (x[64], bits(x[64] & 3, {0: "PIO3", 1: "PIO4"})))
    row("w65-68 cycle ns", lambda x: "%d/%d/%d/%d" % tuple(x[65:69]))
    row("w80 major version", lambda x: "0x%04x (%s)" % (
        x[80], ", ".join("ATA-%d" % b for b in range(1, 15) if x[80] & (1 << b)) or "-"))
    row("w81 minor version", lambda x: "0x%04x" % x[81])
    row("w82 supported", lambda x: "0x%04x (%s)" % (x[82], bits(x[82], W82)))
    row("w83 supported", lambda x: "0x%04x (%s)" % (x[83], bits(x[83], W83)))
    row("w84 supported ext", lambda x: "0x%04x (%s)" % (x[84], bits(x[84], W84)))
    row("w85 enabled", lambda x: "0x%04x (%s)" % (x[85], bits(x[85], W82)))
    row("w86 enabled", lambda x: "0x%04x (%s)" % (x[86], bits(x[86], W86)))
    row("w87 default", lambda x: "0x%04x (%s)" % (x[87], bits(x[87], W87)))
    row("w88 Ultra DMA", lambda x: "0x%04x (%s)" % (x[88], bits(x[88], W88)), TOSHIBA["interface"])
    row("w91 APM level", lambda x: "0x%04x" % x[91])
    row("w93 reset/cable", lambda x: "0x%04x (%s)" % (x[93], bits(x[93], W93)))
    row("w94 AAM", lambda x: "0x%04x" % x[94])
    row("w106 sector size", lambda x: "0x%04x (%s)" % (
        x[106], "valid: " + bits(x[106], W106) if (x[106] & 0xc000) == 0x4000 else "not reported"),
        TOSHIBA["sector"])
    row("w117-118 logical sector", lambda x: "%d words" % (x[117] | x[118] << 16))
    row("w128 security", lambda x: "0x%04x" % x[128])
    row("w217 rotation", lambda x: "%d" % x[217], TOSHIBA["rpm"] + " rpm")
    row("w255 integrity", lambda x: "0x%04x (%s)" % (x[255], checksum_state(x)))
    md += ["", "Other public Toshiba MK1634GAL data: buffer %s; %s." % (TOSHIBA["buffer"], TOSHIBA["power"]), ""]

    md += ["## Words that differ", "", "| word | " + " | ".join(names) + " | meaning |",
           "|---|" + "---|" * (len(names) + 1)]
    for i in range(256):
        vals = [w[n][i] for n in names]
        if len(set(vals)) > 1:
            meaning = MEANING.get(i, "")
            for a, b in MULTI.items():
                if a < i <= b:
                    meaning = "(cont. of w%d)" % a
            md.append("| %d | %s | %s |" % (i, " | ".join("0x%04x" % v for v in vals), meaning))
    (out / "identify_decoded.md").write_text("\n".join(md) + "\n")

    # ---- command acceptance implied by IDENTIFY --------------------------
    def cap(x):
        c = {}
        c["SET FEATURES xfer PIO3/PIO4"] = "PIO3:%s PIO4:%s" % (
            "yes" if x[64] & 1 else "no", "yes" if x[64] & 2 else "no")
        c["SET FEATURES xfer MWDMA0-2"] = ",".join("MW%d" % i for i in range(3) if x[63] & (1 << i)) or "none"
        c["SET FEATURES xfer UDMA0-6"] = ",".join("U%d" % i for i in range(7) if x[88] & (1 << i)) or "none"
        c["  (w53 bit2 says w88 valid)"] = "yes" if x[53] & 4 else "NO"
        c["SET FEATURES 0x02/0x82 write cache"] = "yes" if x[82] & (1 << 5) else "abort"
        c["SET FEATURES 0xAA/0x55 look-ahead"] = "yes" if x[82] & (1 << 6) else "abort"
        c["SET FEATURES 0x05/0x85 APM"] = "yes" if x[83] & (1 << 3) else "abort"
        c["SET FEATURES 0x42/0xC2 AAM"] = "yes" if x[83] & (1 << 9) else "abort"
        c["SET FEATURES 0x06/0x86/0x07 PUIS"] = "yes" if x[83] & (1 << 5) else "abort"
        c["SMART (0xB0) READ DATA/RETURN STATUS"] = "yes" if x[82] & 1 else "abort"
        c["SMART READ LOG 0x01 (error log)"] = "yes" if x[84] & 1 else "abort"
        c["SMART self-test / log 0x06"] = "yes" if x[84] & 2 else "abort"
        c["READ LOG EXT (0x2F, GPL)"] = "yes" if x[84] & (1 << 5) else "abort"
        c["48-bit commands (0x24/0x25/0x34/0x35/0xEA...)"] = "yes" if x[83] & (1 << 10) else "abort"
        c["FLUSH CACHE EXT (0xEA)"] = "yes" if x[83] & (1 << 13) else "abort"
        c["Power mgmt (0xE0-0xE6)"] = "yes" if x[82] & (1 << 3) else "not advertised"
        c["IDLE IMMEDIATE w/ UNLOAD"] = "yes" if x[84] & (1 << 13) else "no"
        c["HPA (0xF8/0xF9, 0x27/0x37)"] = "yes" if x[82] & (1 << 10) else "abort"
        c["Security (0xF1-0xF6, e.g. FREEZE LOCK)"] = "yes" if x[82] & (1 << 1) else "abort"
        c["DCO (0xB1)"] = "yes" if x[83] & (1 << 11) else "abort"
        c["DOWNLOAD MICROCODE (0x92)"] = "yes" if x[83] & 1 else "abort"
        c["CFA feature set"] = "yes" if x[83] & (1 << 2) else "no"
        c["READ/WRITE MULTIPLE max"] = "%d" % (x[47] & 0xff)
        return c
    caps = {n: cap(w[n]) for n in names}
    md = ["# Commands implied by each IDENTIFY image", "",
          "What a drive that follows ATA/ATAPI-7 would do with each command, derived only from",
          "its IDENTIFY words ('abort' = the device returns ERR with ABRT).  The iFlash image",
          "contains garbage in words 48-53 and is evidently not enforced by its firmware, so its",
          "column is what it *claims*, not necessarily what it does.  The Hitachi is a real drive",
          "and is expected to enforce its claims.", "",
          "| command | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    for k in caps[names[0]]:
        md.append("| %s | %s |" % (k, " | ".join(caps[n][k] for n in names)))
    (out / "identify_commands.md").write_text("\n".join(md) + "\n")
    for n in names:
        print("%-8s model=%r fw=%r checksum=%s" % (n, ata_string(w[n], 27, 46),
                                                   ata_string(w[n], 23, 26), checksum_state(w[n])))
    print("wrote", out)


if __name__ == "__main__":
    main()

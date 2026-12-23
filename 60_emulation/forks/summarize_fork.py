#!/usr/bin/env python3
"""Summarise the fork runs (forks/runs-<OS>/) into forks/RESULTS-fork.md / .tsv and
compare the Rockbox runs with the original 29-case results (../runs/RESULTS.tsv).

Usage:  python3 60_emulation/forks/summarize_fork.py
Reads only runs-<OS>/<case>/{env.txt,ata.log,summary.txt,shot-*.png,SKIPPED.txt}.
"""
import collections
import csv
import pathlib
import re
import struct
import zlib

F = pathlib.Path(__file__).resolve().parent
EMU = F.parent
OSES = ["rockbox", "stock204", "stock205", "reprise204", "reprise205"]
CMD_RE = re.compile(r"t=\s*(\d+)us #(\d+) CMD 0x([0-9a-f]{2}) (.+?)\s+feat=0x([0-9a-f]{2}) cnt=(\d+) lba=(\d+) dev=0x([0-9a-f]{2})(.*)")

# Screens identified by eye (see the PNGs).  Frames whose status bar shows the
# wall clock / battery are matched by similarity to a reference frame instead of
# by hash; fixed text screens are matched by hash (they are identical to the
# hashes of ../summarize_runs.py: the fork draws them pixel-identically).
HASHES = {
    "40a8f3a48efed14a": "'ATA error: -2147483645' / 'Press button to debug'",
    "bf9da4d8b262bbf8": "'No partition found (0). Insert USB cable and fix it.'",
}
REFS = [  # (case whose final frame is the reference, label)
    ("D1_C1+strict", "Rockbox main menu (user theme)"),
    ("K2_D1+irq-bit2only-no-xferdone",
     "Rockbox menu, built-in font, after 'Installation incomplete' (disk never read)"),
]


def read_png(p):
    """Decode the 8-bit RGB, filter-0 PNGs written by run_case_fork.sh."""
    b = p.read_bytes()
    pos, idat, w = 8, b"", 0
    while pos < len(b):
        n = struct.unpack(">I", b[pos:pos + 4])[0]
        t = b[pos + 4:pos + 8]
        if t == b"IHDR":
            w, h = struct.unpack(">II", b[pos + 8:pos + 16])
        elif t == b"IDAT":
            idat += b[pos + 8:pos + 8 + n]
        pos += 12 + n
    raw = zlib.decompress(idat)
    row = 1 + 3 * w
    return b"".join(raw[i * row + 1:(i + 1) * row] for i in range(len(raw) // row))


def diff_ratio(a, b):
    if len(a) != len(b):
        return 1.0
    return sum(1 for i in range(0, len(a), 3) if a[i:i + 3] != b[i:i + 3]) / (len(a) / 3)


def classify(png, sha, refs):
    if sha in HASHES:
        return HASHES[sha]
    px = read_png(png)
    for label, ref in refs:
        if diff_ratio(px, ref) < 0.05:
            return label
    return "unknown sha " + sha


def parse(d, refs):
    env = (d / "env.txt").read_text().splitlines()
    envvars = []
    for l in env:
        if l.startswith("env "):
            k, v = l[4:].split("=", 1)
            envvars.append(k.replace("IPOD_", "") + "=" + v.rsplit("/", 1)[-1])
    log = (d / "ata.log").read_text(errors="replace").splitlines() if (d / "ata.log").exists() else []
    cmds = collections.Counter()
    first_rw = last = None
    for l in log:
        m = CMD_RE.match(l)
        if not m:
            continue
        t, _, op, name = int(m.group(1)), m.group(2), m.group(3), m.group(4).strip()
        cmds[name] += 1
        last = t
        if op in ("c8", "ca", "25", "35", "20", "30", "24", "34") and first_rw is None:
            first_rw = t
    held_t = [int(re.match(r"t=\s*(\d+)us", l).group(1)) for l in log if " HOLD CMD " in l]
    if held_t and (first_rw is None or held_t[0] < first_rw):
        first_rw = held_t[0]
    shots = sorted(d.glob("shot-*.png"))
    summ = (d / "summary.txt").read_text().splitlines()
    sha = [s.split("sha=")[1] for s in summ if s.startswith(shots[-1].stem)][0] if shots else "-"
    masks = [l for l in log if "REG ATA_IRQ_MASK" in l]
    mask_vals = sorted({re.search(r"= (0x[0-9a-f]+)", l).group(1) for l in masks})
    return {
        "case": d.name,
        "env": ", ".join(envvars) or "(QEMU defaults)",
        "IDENTIFY": cmds.get("IDENTIFY DEVICE", 0),
        "SET FEATURES": cmds.get("SET FEATURES", 0),
        "READ DMA": cmds.get("READ DMA", 0),
        "WRITE DMA": cmds.get("WRITE DMA", 0),
        "other": sum(v for k, v in cmds.items() if k not in ("IDENTIFY DEVICE", "SET FEATURES", "READ DMA", "WRITE DMA")),
        "ABORT": sum(1 for l in log if "ABORT" in l and "INJECTED" not in l),
        "injected": sum(1 for l in log if "INJECTED" in l),
        "SRST": sum(1 for l in log if "SRST=1" in l),
        "held": len(held_t),
        "first R/W [ms]": "%.1f" % (first_rw / 1000) if first_rw is not None else "-",
        "last cmd [ms]": "%.1f" % (last / 1000) if last is not None else "-",
        "IRQ_MASK values": " ".join(mask_vals) or "-",
        "bit-2 waits": sum(1 for l in masks if "DEVICE interrupt" in l),
        "IRQ-model events": sum(1 for l in log if "IRQ MODEL:" in l),
        "final screen": classify(shots[-1], sha, refs) if shots else "no screenshot",
        "sha": sha,
    }


def cat(label):
    label = label or ""
    if label.startswith("Rockbox main menu"):
        return "menu"
    if "ATA error" in label:
        return "ATA error"
    if "No partition" in label:
        return "No partition"
    return label


cols = ["case", "env", "IDENTIFY", "SET FEATURES", "READ DMA", "WRITE DMA", "other", "ABORT", "injected",
        "SRST", "held", "first R/W [ms]", "last cmd [ms]", "IRQ_MASK values", "bit-2 waits", "IRQ-model events",
        "final screen"]
out = ["# Fork emulation results (generated by 60_emulation/forks/summarize_fork.py)", "",
       "Emulator: smspiegel/qemu-ipod-classic @173ef45c97 + `forks/patches/qemu-drive-profile-fork.patch`",
       "(binary `forks/smspiegel-build/qemu-system-arm`).  Times are QEMU virtual time from machine start.",
       "'IRQ_MASK values' = values the guest wrote to ATA_IRQ_MASK (0x01 = waits for XFER_DONE, bit 0;",
       "0x04 = waits for the device interrupt ATADEV_IRQ, bit 2).  'bit-2 waits' = writes that enable bit 2.",
       "'IRQ-model events' = bit-2 deliveries suppressed or deferred by the K-case knobs (ASSUMPTIONS).", ""]
tsv_rows = []
for os_ in OSES:
    base = F / ("runs-" + os_)
    if not base.is_dir():
        continue
    dirs = sorted(d for d in base.iterdir() if d.is_dir())
    skipped = [d for d in dirs if (d / "SKIPPED.txt").exists()]
    ran = [d for d in dirs if (d / "env.txt").exists() and not (d / "SKIPPED.txt").exists()]
    out.append("## OS = %s" % os_)
    out.append("")
    if skipped:
        reasons = sorted({(d / "SKIPPED.txt").read_text().splitlines()[0].replace("SKIPPED: ", "").replace(str(EMU.parent) + "/", "") for d in skipped})
        out.append("%d case(s) SKIPPED: %s" % (len(skipped), "; ".join(reasons)))
        out.append("")
    if not ran:
        continue
    refs = []
    for c, label in REFS:
        p = base / c / "shot-32s.png"
        if p.exists():
            refs.append((label, read_png(p)))
    rows = [parse(d, refs) for d in ran]
    out.append("| " + " | ".join(cols) + " |")
    out.append("|" + "---|" * len(cols))
    for r in rows:
        out.append("| " + " | ".join(str(r[c]) for c in cols) + " |")
        tsv_rows.append([os_] + [str(r[c]) for c in cols] + [r["sha"]])
    out.append("")
    old_p = EMU / "runs" / "RESULTS.tsv"
    if os_ == "rockbox" and old_p.exists():
        old = {r["case"]: r for r in csv.DictReader(open(old_p), delimiter="\t")}
        out.append("### Rockbox: fork vs. original emulator (`../runs/RESULTS.tsv`)")
        out.append("")
        out.append("| case | final screen (original) | final screen (fork) | READ/WRITE DMA orig -> fork | SRST orig -> fork | first R/W ms orig -> fork | same outcome |")
        out.append("|---|---|---|---|---|---|---|")
        same = 0
        n = 0
        for r in rows:
            o = old.get(r["case"])
            if not o:
                continue
            n += 1
            ok = cat(o["final screen"]) == cat(r["final screen"]) and o["READ DMA"] == str(r["READ DMA"]) \
                and o["WRITE DMA"] == str(r["WRITE DMA"]) and o["SRST"] == str(r["SRST"])
            same += ok
            out.append("| %s | %s | %s | %s/%s -> %s/%s | %s -> %s | %s -> %s | %s |" % (
                r["case"], cat(o["final screen"]), cat(r["final screen"]), o["READ DMA"], o["WRITE DMA"],
                r["READ DMA"], r["WRITE DMA"], o["SRST"], r["SRST"], o["first R/W [ms]"], r["first R/W [ms]"],
                "yes" if ok else "**NO**"))
        out.append("")
        out.append("%d of %d ported cases give the same outcome (final screen class, READ/WRITE DMA and SRST counts)." % (same, n))
        out.append("")
(F / "RESULTS-fork.md").write_text("\n".join(out) + "\n")
with open(F / "RESULTS-fork.tsv", "w") as f:
    f.write("\t".join(["os"] + cols + ["sha"]) + "\n")
    for r in tsv_rows:
        f.write("\t".join(r) + "\n")
print((F / "RESULTS-fork.md").read_text())

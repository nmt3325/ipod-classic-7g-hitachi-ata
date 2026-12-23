#!/usr/bin/env python3
"""One-off source edit (applied 2026-12-22, already contained in
qemu-drive-profile.patch): adds IPOD_ATA_BUSY_STATUS, "spin-up model 3".

Model 1 (IPOD_ATA_BUSY_MS) answers every status read during the busy period
with 0x80 (BSY only).  Model 3 answers with another byte instead, e.g.
  0xff  a bus that the drive does not drive yet: every bit reads 1, so BSY and
        ERR (and DRDY, DRQ, ...) are all set;
  0x81  BSY together with ERR.
RepriseOS (payload/rvx/disk.c, 2026) reports that flash adapters' bridges can
read 0xff for a while after each power-up, and that Apple's osos 2.0.5
ATA_WaitNotBusy tests ERR before BSY, so such a status fails ATA_Open at once.
Rockbox 4.0's ata_wait_for_not_bsy() tests only BSY.  The model shows how the
Rockbox side reacts; nothing measured on the real Hitachi says it reads 0xff.

Usage: add_busy_status.py <qemu-src>
"""
import pathlib
import sys

src = pathlib.Path(sys.argv[1]) / "hw/arm/ipod_classic/ipod_classic_ata.c"
t = src.read_text()


def sub(old, new, count=1):
    global t
    n = t.count(old)
    if n != count:
        sys.exit("anchor found %d times (want %d): %r" % (n, count, old[:70]))
    t = t.replace(old, new)


if "IPOD_ATA_BUSY_STATUS" in t:
    sys.exit("already applied")

sub(""" *                               released (a crude spin-up model)
""", """ *                               released (a crude spin-up model)
 *   IPOD_ATA_BUSY_STATUS=<n>    spin-up model 3: the status byte read during
 *                               the IPOD_ATA_BUSY_MS period; default 0x80
 *                               (BSY only).  0xff = a bus the drive does not
 *                               drive yet (BSY and ERR both read 1), 0x81 =
 *                               BSY with ERR.  An ASSUMPTION, not a measured
 *                               property (see add_busy_status.py)
""")
sub("""    bool busy_reported;
""", """    bool busy_reported;
    int busy_status;           /* spin-up model 3, see header */
""")
sub("""    v = getenv("IPOD_ATA_BUSY_MS");
    if (v && *v) {
        dp.busy_ns = strtoll(v, NULL, 0) * 1000000LL;
    }
""", """    v = getenv("IPOD_ATA_BUSY_MS");
    if (v && *v) {
        dp.busy_ns = strtoll(v, NULL, 0) * 1000000LL;
    }
    v = getenv("IPOD_ATA_BUSY_STATUS");
    dp.busy_status = (v && *v) ? (int)(strtoul(v, NULL, 0) & 0xff) : BUSY_STAT;
""")
sub("""    dp_log("BSY asserted for %" PRId64 " ms (%s)", dp.busy_ns / 1000000, why);
""", """    dp_log("BSY asserted for %" PRId64 " ms (%s)", dp.busy_ns / 1000000, why);
    if (dp.busy_status != BUSY_STAT) {
        dp_log("spin-up model 3: status reads 0x%02x until BSY is released",
               dp.busy_status);
    }
""")
sub("""            /* spin-up model: the drive has not posted its signature yet */
            s->rdata = BUSY_STAT;
""", """            /* spin-up model: the drive has not posted its signature yet */
            s->rdata = dp.busy_status;
""")
src.write_text(t)
print("patched", src)

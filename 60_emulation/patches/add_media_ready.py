#!/usr/bin/env python3
"""One-off source edit (applied 2026-12-22, already contained in
qemu-drive-profile.patch): adds IPOD_ATA_MEDIA_READY_MS, "spin-up model 2".

Model 1 (IPOD_ATA_BUSY_MS) keeps BSY set after reset, so even IDENTIFY waits.
Model 2 lets the drive answer non-media commands (IDENTIFY, SET FEATURES,
SMART) at once, but a media read/write that arrives before the media is ready
is held with BSY set until <n> ms of virtual time after machine start; the
first status poll after that starts it.  A soft reset (device-control SRST) or
a hardware reset (ATA_SWRST) cancels the held command; the ready time does not
move, because a reset does not stop a spindle that is already spinning up.

This is an ASSUMPTION used to see how Rockbox's timeouts/retries react, not a
measured property of the Hitachi drive.

Usage: add_media_ready.py <qemu-src>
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


if "IPOD_ATA_MEDIA_READY_MS" in t:
    sys.exit("already applied")

sub(""" *                               commands fail the same way
""", """ *                               commands fail the same way
 *   IPOD_ATA_MEDIA_READY_MS=<n> spin-up model 2: non-media commands are
 *                               answered at once, but a media read/write
 *                               issued before n ms of virtual time (from
 *                               machine start) is held with BSY set until
 *                               then; SRST / ATA_SWRST cancel the held
 *                               command and do not move the ready time.
 *                               An ASSUMPTION, not a measured property
""")

sub("""    uint64_t ninjected;
} DriveProfile;""", """    uint64_t ninjected;
    int64_t media_ready_at;    /* spin-up model 2, see header */
    bool held;
    uint8_t held_cmd;
    int64_t held_since;
} DriveProfile;""")

sub("""    v = getenv("IPOD_ATA_BUSY_MS");
    if (v && *v) {
        dp.busy_ns = strtoll(v, NULL, 0) * 1000000LL;
    }
""", """    v = getenv("IPOD_ATA_BUSY_MS");
    if (v && *v) {
        dp.busy_ns = strtoll(v, NULL, 0) * 1000000LL;
    }
    v = getenv("IPOD_ATA_MEDIA_READY_MS");
    if (v && *v) {
        dp.media_ready_at = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) +
                            strtoll(v, NULL, 0) * 1000000LL;
    }
""")

sub("""                   dp.fail_every, dp.fail_first);
        }
""", """                   dp.fail_every, dp.fail_first);
        }
        if (dp.media_ready_at) {
            dp_log("PROFILE spin-up model 2: media R/W held with BSY until "
                   "t=%" PRId64 "us (ASSUMPTION, not a measured property)",
                   dp.media_ready_at / 1000);
        }
""")

sub("""/* NULL = let QEMU's IDE core execute it; otherwise the reason it aborts. */""",
    """/* Spin-up model 2 (IPOD_ATA_MEDIA_READY_MS), see header. */
static bool dp_held_busy(void)
{
    return dp.held &&
           qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) < dp.media_ready_at;
}

static void dp_cancel_held(const char *why)
{
    if (!dp.held) {
        return;
    }
    dp.held = false;
    dp_log("HOLD-CANCEL CMD 0x%02x %s after %" PRId64 " us: %s "
           "(media not ready yet)", dp.held_cmd, dp_cmd_name(dp.held_cmd),
           (qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) - dp.held_since) / 1000,
           why);
}

/* NULL = let QEMU's IDE core execute it; otherwise the reason it aborts. */""")

# status poll: keep BSY while held, start the command once the media is ready
sub("""        if ((offset == S5L8702_ATA_PIO_CSD ||
             offset == S5L8702_ATA_PIO_DAD) && dp_busy()) {""",
    """        if ((offset == S5L8702_ATA_PIO_CSD ||
             offset == S5L8702_ATA_PIO_DAD) && dp.held) {
            if (dp_held_busy()) {
                s->rdata = BUSY_STAT;
                s->rdata_valid = true;
                return s->rdata;
            } else {
                IDEState *his = ide_bus_active_if(&s->bus);
                char verdict[96];

                dp.held = false;
                snprintf(verdict, sizeof(verdict),
                         "executed by drive model (held %" PRId64
                         " us, spin-up model 2)",
                         (qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) -
                          dp.held_since) / 1000);
                dp_log_cmd(his, dp.held_cmd, verdict);
                ide_ioport_write(&s->bus, ata_ioport(S5L8702_ATA_PIO_CSD),
                                 dp.held_cmd);
            }
        }
        if ((offset == S5L8702_ATA_PIO_CSD ||
             offset == S5L8702_ATA_PIO_DAD) && dp_busy()) {""")

sub("""        if (value & 1) {
            ide_bus_reset(&s->bus);
            s->rdata_valid = false;
        }""", """        if (value & 1) {
            dp_cancel_held("hardware reset (ATA_SWRST)");
            ide_bus_reset(&s->bus);
            s->rdata_valid = false;
        }""")

sub("""        ide_ctrl_write(&s->bus, 0, value);
        if (was_rst && !(value & IDE_CTRL_RESET)) {""",
    """        if (value & IDE_CTRL_RESET) {
            dp_cancel_held("device-control SRST");
        }
        ide_ctrl_write(&s->bus, 0, value);
        if (was_rst && !(value & IDE_CTRL_RESET)) {""")

sub("""        if (dp_busy()) {
            dp_log("CMD 0x%02x %s written while BSY (spin-up model): ignored",
                   cmd, dp_cmd_name(cmd));
            break;
        }
        dp.cur_cmd = cmd;
        why = dp_reject_reason(is, cmd);
""", """        if (dp_busy()) {
            dp_log("CMD 0x%02x %s written while BSY (spin-up model): ignored",
                   cmd, dp_cmd_name(cmd));
            break;
        }
        if (dp_held_busy()) {
            dp_log("CMD 0x%02x %s written while BSY (held command pending): "
                   "ignored", cmd, dp_cmd_name(cmd));
            break;
        }
        dp.cur_cmd = cmd;
        why = dp_reject_reason(is, cmd);
        if (!why && dp.media_ready_at && dp_is_rw_cmd(cmd) &&
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) < dp.media_ready_at) {
            dp.held = true;
            dp.held_cmd = cmd;
            dp.held_since = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
            dp_log("HOLD CMD 0x%02x %s: media not ready (spin-up model 2), "
                   "BSY until t=%" PRId64 "us", cmd, dp_cmd_name(cmd),
                   dp.media_ready_at / 1000);
            break;
        }
""")

src.write_text(t)
print("patched", src)

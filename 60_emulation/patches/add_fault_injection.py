#!/usr/bin/env python3
"""One-off edit (2026-12-22): add media read/write fault injection to the
drive-profile block and to the command-register hook of apply_drive_profile.py.

Kept in the tree so the history of the patch is reproducible:
    python3 add_fault_injection.py          # edits the two files in place
Refuses to run twice.
"""
import pathlib
import sys

here = pathlib.Path(__file__).resolve().parent
blk = here / "drive_profile_block.c"
app = here / "apply_drive_profile.py"
b = blk.read_text()
a = app.read_text()
if "IPOD_ATA_FAIL_RW_EVERY" in b:
    sys.exit("already applied")


def sub(text, old, new):
    if text.count(old) != 1:
        sys.exit("expected exactly one occurrence of:\n" + old)
    return text.replace(old, new)


b = sub(b, """ *   IPOD_ATA_LOG=<file>         one line per command, verdict, resulting
""", """ *   IPOD_ATA_FAIL_RW_EVERY=<n>  fault injection: every n-th media read/write
 *                               command ends at once with ERR set and
 *                               error=ICRC|ABRT (0x84), moving no data.  This
 *                               is an ASSUMED signal-integrity fault; nothing
 *                               measured on the real drive says it does this
 *   IPOD_ATA_FAIL_RW_FIRST=<n>  fault injection: the first n media read/write
 *                               commands fail the same way
 *   IPOD_ATA_LOG=<file>         one line per command, verdict, resulting
""")
b = sub(b, """    uint32_t last_cfg;
} DriveProfile;""", """    uint32_t last_cfg;
    uint64_t fail_every;       /* fault injection, see header */
    uint64_t fail_first;
    uint64_t nrw_seen;
    uint64_t ninjected;
} DriveProfile;""")
b = sub(b, """    dp.no_lba48 = dp_env_on("IPOD_ATA_NO_LBA48");
""", """    dp.no_lba48 = dp_env_on("IPOD_ATA_NO_LBA48");
    v = getenv("IPOD_ATA_FAIL_RW_EVERY");
    if (v && *v) {
        dp.fail_every = strtoull(v, NULL, 0);
    }
    v = getenv("IPOD_ATA_FAIL_RW_FIRST");
    if (v && *v) {
        dp.fail_first = strtoull(v, NULL, 0);
    }
""")
b = sub(b, """               dp.strict, dp.no_lba48, dp.busy_ns / 1000000, img);
""", """               dp.strict, dp.no_lba48, dp.busy_ns / 1000000, img);
        if (dp.fail_every || dp.fail_first) {
            dp_log("PROFILE fault injection: fail every %" PRIu64
                   " / first %" PRIu64 " media R/W commands with "
                   "ERR, error=0x84 (ASSUMPTION, not a measured property)",
                   dp.fail_every, dp.fail_first);
        }
""")
b = sub(b, """/* NULL = let QEMU's IDE core execute it; otherwise the reason it aborts. */
""", """/* Fault injection for media read/write commands (an assumption, see the
 * header).  Counts every R/W command that reaches the drive. */
static bool dp_inject_rw_fault(uint8_t cmd)
{
    if (!dp_is_rw_cmd(cmd) || (!dp.fail_every && !dp.fail_first)) {
        return false;
    }
    dp.nrw_seen++;
    if ((dp.fail_first && dp.nrw_seen <= dp.fail_first) ||
        (dp.fail_every && dp.nrw_seen % dp.fail_every == 0)) {
        dp.ninjected++;
        return true;
    }
    return false;
}

/* NULL = let QEMU's IDE core execute it; otherwise the reason it aborts. */
""")

a = sub(a, """        dp.cur_cmd = cmd;
        why = dp_reject_reason(is, cmd);
        dp_log_cmd(is, cmd, why);
""", """        dp.cur_cmd = cmd;
        why = dp_reject_reason(is, cmd);
        if (!why && dp_inject_rw_fault(cmd)) {
            dp_log_cmd(is, cmd, "INJECTED FAULT: ERR, error=ICRC|ABRT "
                       "(assumed signal-integrity model)");
            ide_abort_command(is);   /* status=RDY|ERR, error=ABRT */
            is->error |= 0x80;       /* + ICRC */
            ide_bus_set_irq(&s->bus);
            break;
        }
        dp_log_cmd(is, cmd, why);
""")
blk.write_text(b)
app.write_text(a)
print("edited", blk, app)

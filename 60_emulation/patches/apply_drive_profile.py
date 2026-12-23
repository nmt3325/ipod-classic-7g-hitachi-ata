#!/usr/bin/env python3
"""Splice drive_profile_block.c into qemu-ipod-classic's ATA model.

Usage: apply_drive_profile.py <qemu-src>

Idempotent: refuses to run twice (looks for the block's banner).  Every
edit is an exact-string replacement, so a changed upstream file makes the
script stop instead of silently producing a different patch.  The result is
recorded as patches/qemu-drive-profile.patch with `git diff`.
"""
import pathlib
import sys

src = pathlib.Path(sys.argv[1])
here = pathlib.Path(__file__).resolve().parent
ata = src / "hw/arm/ipod_classic/ipod_classic_ata.c"
text = ata.read_text()
block = (here / "drive_profile_block.c").read_text()

if "Drive-profile instrumentation" in text:
    sys.exit("already applied")


def sub(old, new, count=1):
    global text
    n = text.count(old)
    if n != count:
        sys.exit(f"expected {count} occurrence(s), found {n}:\n{old}")
    text = text.replace(old, new)


# 1. headers
sub('#include "qemu/timer.h"\n',
    '#include "qemu/timer.h"\n#include "qemu/error-report.h"\n'
    '#include "qemu/bswap.h"\n')

# 2. the block itself, before the first function that uses it
sub("static void ipod_classic_ata_update_irq(IPodClassicATAState *s)\n",
    block + "static void ipod_classic_ata_update_irq(IPodClassicATAState *s)\n")

# 3. INTRQ: report interrupts that carry an error, and every non-R/W one
sub("""    s->intrq = level;
    if (level) {
        s->reg[S5L8702_ATA_IRQSTAT / 4] |= S5L8702_ATA_INTRQ_BIT;
    }
""", """    s->intrq = level;
    if (level) {
        s->reg[S5L8702_ATA_IRQSTAT / 4] |= S5L8702_ATA_INTRQ_BIT;
        if (dp.log) {
            IDEState *is = ide_bus_active_if(&s->bus);

            if ((is->status & ERR_STAT) || !dp_is_rw_cmd(dp.cur_cmd)) {
                dp_log("INTRQ after CMD 0x%02x: status=0x%02x error=0x%02x%s",
                       dp.cur_cmd, is->status, is->error,
                       (is->status & ERR_STAT) ? "  <-- ERROR" : "");
            }
        }
    }
""")

# 4. BSY model on status / alternate-status reads
sub("""        if (offset == S5L8702_ATA_PIO_DTR) {
            s->rdata = ide_data_readw(&s->bus, 0);""",
    """        if ((offset == S5L8702_ATA_PIO_CSD ||
             offset == S5L8702_ATA_PIO_DAD) && dp_busy()) {
            /* spin-up model: the drive has not posted its signature yet */
            s->rdata = BUSY_STAT;
            s->rdata_valid = true;
            return s->rdata;
        }
        if (offset == S5L8702_ATA_PIO_DTR) {
            s->rdata = ide_data_readw(&s->bus, 0);""")

# 5. soft reset release starts the spin-up window again
sub("""    case S5L8702_ATA_SWRST:
        s->reg[offset / 4] = value;
        if (value & 1) {
            ide_bus_reset(&s->bus);
            s->rdata_valid = false;
        }
        break;
""", """    case S5L8702_ATA_SWRST: {
        uint32_t old = s->reg[offset / 4];

        s->reg[offset / 4] = value;
        if (value & 1) {
            ide_bus_reset(&s->bus);
            s->rdata_valid = false;
        }
        dp_log("REG ATA_SWRST = 0x%08x", (unsigned)value);
        if ((old & 1) && !(value & 1)) {
            dp_start_busy("ATA_SWRST released");
        }
        break;
    }
""")

# 6. device control: log SRST / nIEN changes
sub("""    case S5L8702_ATA_PIO_DAD:
        ide_ctrl_write(&s->bus, 0, value);
        break;
""", """    case S5L8702_ATA_PIO_DAD: {
        bool was_rst = s->bus.cmd & IDE_CTRL_RESET;

        if ((s->bus.cmd ^ value) & 0xff) {
            dp_log("REG device control = 0x%02x (nIEN=%u SRST=%u)",
                   (unsigned)value & 0xff, (unsigned)(value >> 1) & 1,
                   (unsigned)(value >> 2) & 1);
        }
        ide_ctrl_write(&s->bus, 0, value);
        if (was_rst && !(value & IDE_CTRL_RESET)) {
            dp_start_busy("device-control SRST released");
        }
        break;
    }
""")

# 7. command register: verdict, abort, SET FEATURES / SMART post-processing
sub("""    case S5L8702_ATA_PIO_FED:
    case S5L8702_ATA_PIO_SCR:
    case S5L8702_ATA_PIO_LLR:
    case S5L8702_ATA_PIO_LMR:
    case S5L8702_ATA_PIO_LHR:
    case S5L8702_ATA_PIO_DVR:
    case S5L8702_ATA_PIO_CSD:
        /* Port 7 is the command register; the IDE core executes on write. */
        ide_ioport_write(&s->bus, ata_ioport(offset), value);
        break;
""", """    case S5L8702_ATA_PIO_CSD: {
        IDEState *is = ide_bus_active_if(&s->bus);
        uint8_t cmd = value, feat = is->feature, cnt = is->nsector;
        const char *why;

        if (dp_busy()) {
            dp_log("CMD 0x%02x %s written while BSY (spin-up model): ignored",
                   cmd, dp_cmd_name(cmd));
            break;
        }
        dp.cur_cmd = cmd;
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
        if (why) {
            ide_abort_command(is);   /* status=RDY|ERR, error=ABRT */
            ide_bus_set_irq(&s->bus);
            break;
        }
        ide_ioport_write(&s->bus, ata_ioport(offset), value);
        if (cmd == 0xef) {
            dp_after_set_features(is, feat, cnt);
        } else if (cmd == 0xec) {
            dp_push(is);
        }
        if (cmd == 0xb0 && feat == 0xd0 && dp.have_smart &&
            !(is->status & ERR_STAT)) {
            memcpy(is->io_buffer, dp.smart, 512);
        }
        if (!dp_is_rw_cmd(cmd)) {
            dp_log("    -> status=0x%02x error=0x%02x", is->status,
                   is->error);
        }
        break;
    }
    case S5L8702_ATA_PIO_FED:
    case S5L8702_ATA_PIO_SCR:
    case S5L8702_ATA_PIO_LLR:
    case S5L8702_ATA_PIO_LMR:
    case S5L8702_ATA_PIO_LHR:
    case S5L8702_ATA_PIO_DVR:
        ide_ioport_write(&s->bus, ata_ioport(offset), value);
        break;
""")

# 8. timing / configuration registers
sub("""    default:
        if (offset < S5L8702_ATA_PIO_DTR) {
            s->reg[offset / 4] = value;
        } else {""", """    default:
        if (offset < S5L8702_ATA_PIO_DTR) {
            dp_log_timing(offset, value);
            s->reg[offset / 4] = value;
        } else {""")

# 9. machine reset re-arms the spin-up window and re-presents IDENTIFY
sub("""    s->dma_cb = NULL;
    s->dma_cur = 0;
    s->dma_left = 0;
}

static void ipod_classic_ata_realize""", """    s->dma_cb = NULL;
    s->dma_cur = 0;
    s->dma_left = 0;
    dp_push(&s->bus.ifs[0]);
    dp_start_busy("machine reset");
}

static void ipod_classic_ata_realize""")

# 10. load the profile once the drive exists
sub("""    if (hd) {
        ide_bus_create_drive(&s->bus, 0, hd);
    }
""", """    if (hd) {
        ide_bus_create_drive(&s->bus, 0, hd);
    }
    dp_setup(s);
""")

ata.write_text(text)
print("patched", ata)

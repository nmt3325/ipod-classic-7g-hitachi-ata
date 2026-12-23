/* ====================================================================
 * Drive-profile instrumentation, added for the iPod classic 7G /
 * Hitachi HTC368040H5CE00 investigation (2026-12-22).  Everything is
 * off unless one of these environment variables is set:
 *
 *   IPOD_IDENTIFY=<file>        present this 512-byte IDENTIFY DEVICE
 *                               image instead of QEMU's generic one
 *   IPOD_IDENTIFY_ENDIAN=be|le  byte order of that file; default "be",
 *                               the format of Rockbox's identify_info.bin
 *   IPOD_SMART=<file>           512-byte SMART READ DATA image (raw order)
 *   IPOD_ATA_STRICT=1           abort commands, SET FEATURES sub-commands
 *                               and transfer modes that the IDENTIFY image
 *                               does not advertise (ATA/ATAPI-7 rules)
 *   IPOD_ATA_NO_LBA48=1         additionally abort every 48-bit command
 *   IPOD_ATA_BUSY_MS=<n>        keep BSY set for n ms of virtual time after
 *                               machine reset and after the soft reset is
 *                               released (a crude spin-up model)
 *   IPOD_ATA_FAIL_RW_EVERY=<n>  fault injection: every n-th media read/write
 *                               command ends at once with ERR set and
 *                               error=ICRC|ABRT (0x84), moving no data.  This
 *                               is an ASSUMED signal-integrity fault; nothing
 *                               measured on the real drive says it does this
 *   IPOD_ATA_FAIL_RW_FIRST=<n>  fault injection: the first n media read/write
 *                               commands fail the same way
 *   IPOD_ATA_LOG=<file>         one line per command, verdict, resulting
 *                               status/error, IRQ with error, timing write
 *
 * Not modelled (by design, see REPORT): signal integrity, the flex cable,
 * real drive timing, power draw, vendor-specific behaviour that is not
 * visible in IDENTIFY.  Verdicts are derived from the IDENTIFY words only.
 * ==================================================================== */

typedef struct DriveProfile {
    bool init;
    bool have_id;
    uint16_t id[256];          /* current IDENTIFY words, host order */
    bool have_smart;
    uint8_t smart[512];
    bool strict;
    bool no_lba48;
    int64_t busy_ns;
    int64_t busy_until;
    bool busy_reported;
    FILE *log;
    uint64_t ncmd;
    uint64_t nrw;
    uint64_t nrw_unaligned;
    uint8_t cur_cmd;
    uint32_t last_timing[3];   /* MDMA, PIO, UDMA */
    unsigned cfg_logged;
    uint32_t last_cfg;
    uint64_t fail_every;       /* fault injection, see header */
    uint64_t fail_first;
    uint64_t nrw_seen;
    uint64_t ninjected;
} DriveProfile;

static DriveProfile dp;

static int64_t dp_now_us(void)
{
    return qemu_clock_get_us(QEMU_CLOCK_VIRTUAL);
}

static void G_GNUC_PRINTF(1, 2) dp_log(const char *fmt, ...)
{
    va_list ap;

    if (!dp.log) {
        return;
    }
    fprintf(dp.log, "t=%11" PRId64 "us ", dp_now_us());
    va_start(ap, fmt);
    vfprintf(dp.log, fmt, ap);
    va_end(ap);
    fputc('\n', dp.log);
    fflush(dp.log);
}

static const char *dp_cmd_name(uint8_t c)
{
    switch (c) {
    case 0x00: return "NOP";
    case 0x08: return "DEVICE RESET";
    case 0x10: return "RECALIBRATE";
    case 0x20: return "READ SECTORS";
    case 0x21: return "READ SECTORS (no retry)";
    case 0x24: return "READ SECTORS EXT";
    case 0x25: return "READ DMA EXT";
    case 0x27: return "READ NATIVE MAX ADDRESS EXT";
    case 0x29: return "READ MULTIPLE EXT";
    case 0x2f: return "READ LOG EXT";
    case 0x30: return "WRITE SECTORS";
    case 0x31: return "WRITE SECTORS (no retry)";
    case 0x34: return "WRITE SECTORS EXT";
    case 0x35: return "WRITE DMA EXT";
    case 0x37: return "SET MAX ADDRESS EXT";
    case 0x39: return "WRITE MULTIPLE EXT";
    case 0x3d: return "WRITE DMA FUA EXT";
    case 0x40: return "READ VERIFY SECTORS";
    case 0x42: return "READ VERIFY SECTORS EXT";
    case 0x70: return "SEEK";
    case 0x90: return "EXECUTE DEVICE DIAGNOSTIC";
    case 0x91: return "INITIALIZE DEVICE PARAMETERS";
    case 0x92: return "DOWNLOAD MICROCODE";
    case 0xb0: return "SMART";
    case 0xb1: return "DEVICE CONFIGURATION";
    case 0xc4: return "READ MULTIPLE";
    case 0xc5: return "WRITE MULTIPLE";
    case 0xc6: return "SET MULTIPLE MODE";
    case 0xc8: return "READ DMA";
    case 0xc9: return "READ DMA (no retry)";
    case 0xca: return "WRITE DMA";
    case 0xcb: return "WRITE DMA (no retry)";
    case 0xe0: return "STANDBY IMMEDIATE";
    case 0xe1: return "IDLE IMMEDIATE";
    case 0xe2: return "STANDBY";
    case 0xe3: return "IDLE";
    case 0xe4: return "READ BUFFER";
    case 0xe5: return "CHECK POWER MODE";
    case 0xe6: return "SLEEP";
    case 0xe7: return "FLUSH CACHE";
    case 0xe8: return "WRITE BUFFER";
    case 0xea: return "FLUSH CACHE EXT";
    case 0xec: return "IDENTIFY DEVICE";
    case 0xef: return "SET FEATURES";
    case 0xf1: return "SECURITY SET PASSWORD";
    case 0xf2: return "SECURITY UNLOCK";
    case 0xf3: return "SECURITY ERASE PREPARE";
    case 0xf4: return "SECURITY ERASE UNIT";
    case 0xf5: return "SECURITY FREEZE LOCK";
    case 0xf6: return "SECURITY DISABLE PASSWORD";
    case 0xf8: return "READ NATIVE MAX ADDRESS";
    case 0xf9: return "SET MAX ADDRESS";
    default:   return "?";
    }
}

static bool dp_is_lba48_cmd(uint8_t c)
{
    switch (c) {
    case 0x24: case 0x25: case 0x26: case 0x27: case 0x29: case 0x2a:
    case 0x2b: case 0x2f: case 0x34: case 0x35: case 0x36: case 0x37:
    case 0x38: case 0x39: case 0x3a: case 0x3b: case 0x3d: case 0x3f:
    case 0x42: case 0x43: case 0xea:
        return true;
    default:
        return false;
    }
}

static bool dp_is_rw_cmd(uint8_t c)
{
    switch (c) {
    case 0x20: case 0x21: case 0x24: case 0x25: case 0x29: case 0x30:
    case 0x31: case 0x34: case 0x35: case 0x39: case 0x3d: case 0x40:
    case 0x42: case 0xc4: case 0xc5: case 0xc8: case 0xc9: case 0xca:
    case 0xcb:
        return true;
    default:
        return false;
    }
}

static void dp_checksum(void)
{
    uint8_t sum = 0;
    int i;

    if ((dp.id[255] & 0xff) != 0xa5) {
        return;             /* no checksum signature: leave word 255 alone */
    }
    for (i = 0; i < 255; i++) {
        sum += dp.id[i] & 0xff;
        sum += dp.id[i] >> 8;
    }
    sum += 0xa5;
    dp.id[255] = ((uint16_t)(uint8_t)(0x100 - sum) << 8) | 0xa5;
}

static void dp_push(IDEState *is)
{
    int i;

    if (!dp.have_id || !is) {
        return;
    }
    dp_checksum();
    for (i = 0; i < 256; i++) {
        ((uint16_t *)is->identify_data)[i] = cpu_to_le16(dp.id[i]);
    }
    is->identify_set = 1;
}

static void dp_load_file(const char *path, uint8_t *buf, size_t len,
                         const char *what)
{
    FILE *f = fopen(path, "rb");
    size_t n = 0;

    if (f) {
        n = fread(buf, 1, len, f);
        fclose(f);
    }
    if (n != len) {
        error_report("ipod-ata: cannot read %zu bytes of %s from %s",
                     len, what, path);
        exit(1);
    }
}

static bool dp_env_on(const char *name)
{
    const char *v = getenv(name);

    return v && *v == '1';
}

static void dp_setup(IPodClassicATAState *s)
{
    const char *v;
    IDEState *is = &s->bus.ifs[0];

    if (dp.init) {
        return;
    }
    dp.init = true;

    v = getenv("IPOD_ATA_LOG");
    if (v && *v) {
        dp.log = fopen(v, "w");
    }
    dp.strict = dp_env_on("IPOD_ATA_STRICT");
    dp.no_lba48 = dp_env_on("IPOD_ATA_NO_LBA48");
    v = getenv("IPOD_ATA_FAIL_RW_EVERY");
    if (v && *v) {
        dp.fail_every = strtoull(v, NULL, 0);
    }
    v = getenv("IPOD_ATA_FAIL_RW_FIRST");
    if (v && *v) {
        dp.fail_first = strtoull(v, NULL, 0);
    }
    v = getenv("IPOD_ATA_BUSY_MS");
    if (v && *v) {
        dp.busy_ns = strtoll(v, NULL, 0) * 1000000LL;
    }
    v = getenv("IPOD_IDENTIFY");
    if (v && *v) {
        uint8_t raw[512];
        const char *e = getenv("IPOD_IDENTIFY_ENDIAN");
        bool le = e && !strcmp(e, "le");
        int i;

        dp_load_file(v, raw, sizeof(raw), "IDENTIFY");
        for (i = 0; i < 256; i++) {
            dp.id[i] = le ? (raw[2 * i] | raw[2 * i + 1] << 8)
                          : (raw[2 * i] << 8 | raw[2 * i + 1]);
        }
        dp.have_id = true;
        dp_push(is);
    }
    v = getenv("IPOD_SMART");
    if (v && *v) {
        dp_load_file(v, dp.smart, sizeof(dp.smart), "SMART");
        dp.have_smart = true;
    }
    if (dp.busy_ns) {
        dp.busy_until = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + dp.busy_ns;
    }

    if (dp.log) {
        uint64_t img = is->blk ? is->nb_sectors : 0;

        dp_log("PROFILE identify=%s smart=%s strict=%d no_lba48=%d "
               "busy_ms=%" PRId64 " image_sectors=%" PRIu64,
               dp.have_id ? getenv("IPOD_IDENTIFY") : "(qemu default)",
               dp.have_smart ? getenv("IPOD_SMART") : "(qemu default)",
               dp.strict, dp.no_lba48, dp.busy_ns / 1000000, img);
        if (dp.fail_every || dp.fail_first) {
            dp_log("PROFILE fault injection: fail every %" PRIu64
                   " / first %" PRIu64 " media R/W commands with "
                   "ERR, error=0x84 (ASSUMPTION, not a measured property)",
                   dp.fail_every, dp.fail_first);
        }
        if (dp.have_id) {
            uint32_t l28 = dp.id[60] | (uint32_t)dp.id[61] << 16;
            uint64_t l48 = dp.id[100] | (uint64_t)dp.id[101] << 16 |
                           (uint64_t)dp.id[102] << 32 |
                           (uint64_t)dp.id[103] << 48;

            dp_log("PROFILE id: w47=0x%04x w49=0x%04x w53=0x%04x "
                   "w60-61=%u w63=0x%04x w64=0x%04x w82=0x%04x w83=0x%04x "
                   "w84=0x%04x w85=0x%04x w86=0x%04x w88=0x%04x w93=0x%04x "
                   "w100-103=%" PRIu64 " w106=0x%04x w255=0x%04x",
                   dp.id[47], dp.id[49], dp.id[53], l28, dp.id[63],
                   dp.id[64], dp.id[82], dp.id[83], dp.id[84], dp.id[85],
                   dp.id[86], dp.id[88], dp.id[93], l48, dp.id[106],
                   dp.id[255]);
            if ((uint64_t)l28 != img && l48 != img) {
                dp_log("PROFILE WARNING: IDENTIFY capacity != image size");
            }
        }
    }
}

static bool dp_busy(void)
{
    bool busy = dp.busy_ns &&
                qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) < dp.busy_until;

    if (dp.busy_ns && !busy && !dp.busy_reported) {
        dp.busy_reported = true;
        dp_log("BSY released (spin-up model, %" PRId64 " ms)",
               dp.busy_ns / 1000000);
    }
    return busy;
}

static void dp_start_busy(const char *why)
{
    if (!dp.busy_ns) {
        return;
    }
    dp.busy_until = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + dp.busy_ns;
    dp.busy_reported = false;
    dp_log("BSY asserted for %" PRId64 " ms (%s)", dp.busy_ns / 1000000, why);
}

/* Fault injection for media read/write commands (an assumption, see the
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
static const char *dp_reject_reason(IDEState *is, uint8_t cmd)
{
    const uint16_t *w = dp.id;

    if (dp.no_lba48 && dp_is_lba48_cmd(cmd)) {
        return "ABORT: 48-bit command (LBA48 disabled for this run)";
    }
    if (!dp.strict || !dp.have_id) {
        return NULL;
    }
    if (dp_is_lba48_cmd(cmd) && !(w[83] & (1 << 10))) {
        return "ABORT: 48-bit command but w83 bit10 (LBA48) clear";
    }
    switch (cmd) {
    case 0xea:
        if (!(w[83] & (1 << 13))) {
            return "ABORT: FLUSH CACHE EXT not advertised (w83 b13)";
        }
        break;
    case 0xe7:
        if (!(w[83] & (1 << 12))) {
            return "ABORT: FLUSH CACHE not advertised (w83 b12)";
        }
        break;
    case 0xe0: case 0xe1: case 0xe2: case 0xe3: case 0xe5: case 0xe6:
        if (!(w[82] & (1 << 3))) {
            return "ABORT: power management not advertised (w82 b3)";
        }
        break;
    case 0xe4:
        if (!(w[82] & (1 << 13))) {
            return "ABORT: READ BUFFER not advertised (w82 b13)";
        }
        break;
    case 0xe8:
        if (!(w[82] & (1 << 12))) {
            return "ABORT: WRITE BUFFER not advertised (w82 b12)";
        }
        break;
    case 0xf8: case 0xf9: case 0x27: case 0x37:
        if (!(w[82] & (1 << 10))) {
            return "ABORT: HPA feature set not advertised (w82 b10)";
        }
        break;
    case 0xf1: case 0xf2: case 0xf3: case 0xf4: case 0xf5: case 0xf6:
        if (!(w[82] & (1 << 1))) {
            return "ABORT: security feature set not advertised (w82 b1)";
        }
        break;
    case 0x92:
        if (!(w[83] & 1)) {
            return "ABORT: DOWNLOAD MICROCODE not advertised (w83 b0)";
        }
        break;
    case 0xb1:
        if (!(w[83] & (1 << 11))) {
            return "ABORT: DCO not advertised (w83 b11)";
        }
        break;
    case 0x2f:
        if (!(w[84] & (1 << 5))) {
            return "ABORT: GP logging not advertised (w84 b5)";
        }
        break;
    case 0xc6: {
        unsigned n = is->nsector, max = w[47] & 0xff;

        if (n && (n > max || (n & (n - 1)))) {
            return "ABORT: SET MULTIPLE count not allowed by w47";
        }
        break;
    }
    case 0xb0:
        if (!(w[82] & 1)) {
            return "ABORT: SMART not advertised (w82 b0)";
        }
        switch (is->feature) {
        case 0xd8:              /* ENABLE OPERATIONS works while disabled */
            return NULL;
        case 0xd0: case 0xd1: case 0xd2: case 0xd9: case 0xda:
            break;
        case 0xd4:
            if (is->sector != 0x00 && !(w[84] & (1 << 1))) {
                return "ABORT: SMART self-test not advertised (w84 b1)";
            }
            break;
        case 0xd5: case 0xd6:
            switch (is->sector) {
            case 0x00:
                if (!(w[84] & ((1 << 0) | (1 << 5)))) {
                    return "ABORT: SMART log directory not advertised";
                }
                break;
            case 0x01: case 0x02: case 0x03:
                if (!(w[84] & (1 << 0))) {
                    return "ABORT: SMART error log not advertised (w84 b0)";
                }
                break;
            case 0x06: case 0x07:
                if (!(w[84] & (1 << 1))) {
                    return "ABORT: SMART self-test log not advertised (w84 b1)";
                }
                break;
            default:
                if (is->sector < 0x80) {
                    return "ABORT: SMART log address not defined";
                }
                break;
            }
            break;
        default:
            return "ABORT: SMART sub-command not supported";
        }
        if (!(w[85] & 1)) {
            return "ABORT: SMART feature set disabled (w85 b0)";
        }
        break;
    case 0xef:
        switch (is->feature) {
        case 0x03: {
            unsigned m = is->nsector, n = m & 7;

            switch (m >> 3) {
            case 0:
                break;
            case 1:
                if (n > 2 && !((w[53] & 2) && (w[64] & (1 << (n - 3))))) {
                    return "ABORT: PIO mode not advertised (w64)";
                }
                break;
            case 2:
                return "ABORT: single-word DMA not supported";
            case 4:
                if (!(w[63] & (1 << n))) {
                    return "ABORT: MWDMA mode not advertised (w63)";
                }
                break;
            case 8:
                if (!(w[53] & 4) || !(w[88] & (1 << n))) {
                    return "ABORT: UDMA mode not advertised (w88)";
                }
                break;
            default:
                return "ABORT: invalid transfer mode value";
            }
            break;
        }
        case 0x02: case 0x82:
            if (!(w[82] & (1 << 5))) {
                return "ABORT: write cache not advertised (w82 b5)";
            }
            break;
        case 0xaa: case 0x55:
            if (!(w[82] & (1 << 6))) {
                return "ABORT: look-ahead not advertised (w82 b6)";
            }
            break;
        case 0x05: case 0x85:
            if (!(w[83] & (1 << 3))) {
                return "ABORT: APM not advertised (w83 b3)";
            }
            break;
        case 0x42: case 0xc2:
            if (!(w[83] & (1 << 9))) {
                return "ABORT: AAM not advertised (w83 b9)";
            }
            break;
        case 0x06: case 0x86: case 0x07:
            if (!(w[83] & (1 << 5))) {
                return "ABORT: PUIS not advertised (w83 b5)";
            }
            break;
        case 0x66: case 0xcc:
            break;
        default:
            return "ABORT: SET FEATURES sub-command not supported";
        }
        break;
    }
    return NULL;
}

static void dp_log_cmd(IDEState *is, uint8_t cmd, const char *verdict)
{
    bool l48 = dp_is_lba48_cmd(cmd);
    uint64_t lba;
    uint32_t cnt;
    char extra[128] = "";

    if (dp_is_rw_cmd(cmd)) {
        dp.nrw++;
    }
    if (!dp.log) {
        return;
    }
    if (l48) {
        lba = (uint64_t)is->hob_hcyl << 40 | (uint64_t)is->hob_lcyl << 32 |
              (uint64_t)is->hob_sector << 24 | (uint64_t)is->hcyl << 16 |
              (uint64_t)is->lcyl << 8 | is->sector;
        cnt = (uint32_t)is->hob_nsector << 8 | is->nsector;
        if (!cnt) {
            cnt = 65536;
        }
    } else {
        lba = (uint64_t)(is->select & 0x0f) << 24 |
              (uint64_t)is->hcyl << 16 | (uint64_t)is->lcyl << 8 |
              is->sector;
        cnt = is->nsector ? is->nsector : 256;
    }
    if (cmd == 0xef) {
        if (is->feature == 0x03) {
            static const char *const kinds[] = {
                "PIOdefault", "PIO", "SWDMA", "?", "MWDMA", "?", "?", "?",
                "UDMA"
            };
            unsigned k = is->nsector >> 3;

            snprintf(extra, sizeof(extra), " [transfer mode %s%u]",
                     k < 9 ? kinds[k] : "?", is->nsector & 7);
        } else {
            snprintf(extra, sizeof(extra), " [sub 0x%02x value 0x%02x]",
                     is->feature, is->nsector);
        }
    } else if (cmd == 0xb0) {
        snprintf(extra, sizeof(extra),
                 " [SMART sub 0x%02x log 0x%02x sig 0x%02x%02x]",
                 is->feature, is->sector, is->hcyl, is->lcyl);
    } else if (dp_is_rw_cmd(cmd)) {
        bool al = !(lba & 7) && !(cnt & 7);

        if (!al) {
            dp.nrw_unaligned++;
        }
        snprintf(extra, sizeof(extra), " [%s, 4KiB-aligned=%s]",
                 l48 ? "LBA48" : "LBA28", al ? "yes" : "NO");
    }
    dp_log("#%" PRIu64 " CMD 0x%02x %-27s feat=0x%02x cnt=%u lba=%" PRIu64
           " dev=0x%02x%s => %s", ++dp.ncmd, cmd, dp_cmd_name(cmd),
           is->feature, cnt, lba, is->select, extra,
           verdict ? verdict : "executed by drive model");
}

static void dp_after_set_features(IDEState *is, uint8_t feat, uint8_t cnt)
{
    if (!dp.have_id) {
        return;
    }
    if (!(is->status & ERR_STAT)) {
        switch (feat) {
        case 0x03: {
            unsigned n = cnt & 7;

            dp.id[62] &= 0x00ff;
            dp.id[63] &= 0x00ff;
            dp.id[88] &= 0x00ff;
            if ((cnt >> 3) == 4) {
                dp.id[63] |= 1 << (n + 8);
            } else if ((cnt >> 3) == 8) {
                dp.id[88] |= 1 << (n + 8);
            }
            break;
        }
        case 0x02: dp.id[85] |= 1 << 5; break;
        case 0x82: dp.id[85] &= ~(1 << 5); break;
        case 0xaa: dp.id[85] |= 1 << 6; break;
        case 0x55: dp.id[85] &= ~(1 << 6); break;
        case 0x05:
            dp.id[86] |= 1 << 3;
            dp.id[91] = (dp.id[91] & 0xff00) | cnt;
            break;
        case 0x85: dp.id[86] &= ~(1 << 3); break;
        case 0x42:
            dp.id[86] |= 1 << 9;
            dp.id[94] = (dp.id[94] & 0xff00) | cnt;
            break;
        case 0xc2: dp.id[86] &= ~(1 << 9); break;
        default: break;
        }
    }
    /* QEMU's core rewrites words 62/63/85/88 with its own values: undo. */
    dp_push(is);
}

static void dp_log_timing(hwaddr offset, uint32_t value)
{
    int idx = -1;
    static const char *const names[] = { "MDMA_TIME", "PIO_TIME",
                                         "UDMA_TIME" };

    switch (offset) {
    case S5L8702_ATA_MDMA_TIME: idx = 0; break;
    case S5L8702_ATA_PIO_TIME:  idx = 1; break;
    case S5L8702_ATA_UDMA_TIME: idx = 2; break;
    case S5L8702_ATA_CFG:
        if (value != dp.last_cfg && dp.cfg_logged < 40) {
            dp.cfg_logged++;
            dp_log("REG ATA_CFG = 0x%08x%s", value,
                   dp.cfg_logged == 40 ? " (further CFG writes not logged)"
                                       : "");
        }
        dp.last_cfg = value;
        return;
    default:
        return;
    }
    if (dp.last_timing[idx] != value) {
        dp.last_timing[idx] = value;
        dp_log("REG ATA_%s = 0x%08x", names[idx], value);
    }
}
/* ==================== end of drive-profile block ==================== */


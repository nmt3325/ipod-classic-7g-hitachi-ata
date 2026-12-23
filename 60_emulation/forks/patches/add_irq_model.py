#!/usr/bin/env python3
"""Add an ATA interrupt model (IRQ bits / non-data INTRQ / delay) to the
drive-profile block, on top of the smspiegel/mica-angeli fork's
ipod_classic_ata.c (which raises the device INTRQ on ATA_IRQ bit 0|2).

Environment (all optional; default = the fork's behaviour, unchanged):
  IPOD_ATA_IRQ_BITS=0x05      ATA_IRQ bits latched per device INTRQ
                              (0x01 = pre-fork model: bit 0 only, i.e. the
                              ATADEV_IRQ bit 2 never arrives)
  IPOD_ATA_DEVIRQ_NONDATA=0   bit 2 is NOT latched after non-data commands
                              (SET FEATURES, IDLE, SMART ENABLE/STATUS, ...)
  IPOD_ATA_DEVIRQ_DELAY_MS=N  bit 2 is latched N ms (virtual) late
All three are ASSUMPTIONS used to bracket behaviour; none is a measured
property of the Hitachi drive.
"""
import sys

path = sys.argv[1]
src = open(path).read()

def sub(old, new, count=1):
    global src
    n = src.count(old)
    assert n == count, (old[:60], n)
    src = src.replace(old, new)

# 1. state
sub("""    bool held;
    uint8_t held_cmd;
    int64_t held_since;
} DriveProfile;
""", """    bool held;
    uint8_t held_cmd;
    int64_t held_since;
    /* interrupt model (add_irq_model.py) */
    uint8_t cur_feat;
    uint32_t irq_bits;         /* ATA_IRQ bits per device INTRQ */
    bool devirq_nondata;       /* bit 2 after non-data commands */
    int64_t devirq_delay_ns;   /* bit 2 reported late */
    QEMUTimer *irq_timer;
    void *irq_opaque;
    uint32_t irq_pending;
    uint32_t last_irqmask;
    uint64_t nmask_writes;
    uint64_t nirq;
    uint64_t nirq_suppressed;
    uint64_t nirq_delayed;
} DriveProfile;

static void dp_irq_timer_cb(void *opaque);
""")

# 2. setup: parse env, after IPOD_ATA_MEDIA_READY_MS parsing
sub("""    v = getenv("IPOD_IDENTIFY");
    if (v && *v) {
        uint8_t raw[512];""", """    v = getenv("IPOD_ATA_IRQ_BITS");
    dp.irq_bits = (v && *v) ? (uint32_t)strtoul(v, NULL, 0) & 0x1f
                            : S5L8702_ATA_INTRQ_BIT;
    v = getenv("IPOD_ATA_DEVIRQ_NONDATA");
    dp.devirq_nondata = !(v && *v == '0');
    v = getenv("IPOD_ATA_DEVIRQ_DELAY_MS");
    if (v && *v) {
        dp.devirq_delay_ns = strtoll(v, NULL, 0) * 1000000LL;
    }
    dp.irq_opaque = s;
    dp.irq_timer = timer_new_ns(QEMU_CLOCK_VIRTUAL, dp_irq_timer_cb, s);
    dp.last_irqmask = 0xffffffffu;
    v = getenv("IPOD_IDENTIFY");
    if (v && *v) {
        uint8_t raw[512];""")

# 3. log the interrupt model in the PROFILE header
sub("""        if (dp.media_ready_at) {
            dp_log("PROFILE spin-up model 2: media R/W held with BSY until """, """        dp_log("PROFILE irq model: ATA_IRQ bits per INTRQ=0x%02x "
               "(fork default 0x%02x, pre-fork 0x01) devirq_nondata=%d "
               "devirq_delay_ms=%" PRId64 "%s", dp.irq_bits,
               (unsigned)S5L8702_ATA_INTRQ_BIT, dp.devirq_nondata,
               dp.devirq_delay_ns / 1000000,
               (dp.irq_bits != S5L8702_ATA_INTRQ_BIT || !dp.devirq_nondata ||
                dp.devirq_delay_ns) ? " (ASSUMPTION, not a measured property)"
                                    : "");
        if (dp.media_ready_at) {
            dp_log("PROFILE spin-up model 2: media R/W held with BSY until """)

# 4. data/non-data classification helper, after dp_is_rw_cmd()
sub("""static void dp_checksum(void)""", """/* Commands that move data (PIO data-in/out or DMA). Everything else is a
 * non-data command whose completion is signalled only by INTRQ. */
static bool dp_is_data_cmd(uint8_t c, uint8_t feat)
{
    if (dp_is_rw_cmd(c)) {
        return true;
    }
    switch (c) {
    case 0xec: case 0xa1: case 0xe4: case 0xe8: case 0x2f: case 0x3f:
    case 0x92: case 0x47: case 0x57:
        return true;
    case 0xb0:
        return feat == 0xd0 || feat == 0xd1 || feat == 0xd5 || feat == 0xd6;
    default:
        return false;
    }
}

static void dp_checksum(void)""")

# 5. remember the feature register of the current command
sub("""        dp.cur_cmd = cmd;
        why = dp_reject_reason(is, cmd);""", """        dp.cur_cmd = cmd;
        dp.cur_feat = feat;
        why = dp_reject_reason(is, cmd);""")

# 6. interrupt delivery
sub("""    s->intrq = level;
    if (level) {
        s->reg[S5L8702_ATA_IRQSTAT / 4] |= S5L8702_ATA_INTRQ_BIT;""", """    s->intrq = level;
    if (level) {
        uint32_t bits = dp.init ? dp.irq_bits : S5L8702_ATA_INTRQ_BIT;
        uint32_t dev = bits & S5L8702_ATA_IRQ_ATADEV;

        dp.nirq++;
        if (dev && !dp.devirq_nondata &&
            !dp_is_data_cmd(dp.cur_cmd, dp.cur_feat)) {
            bits &= ~S5L8702_ATA_IRQ_ATADEV;
            dp.nirq_suppressed++;
            dp_log("IRQ MODEL: ATADEV_IRQ (bit 2) after non-data CMD 0x%02x "
                   "%s NOT reported (IPOD_ATA_DEVIRQ_NONDATA=0, ASSUMPTION)",
                   dp.cur_cmd, dp_cmd_name(dp.cur_cmd));
        } else if (dev && dp.devirq_delay_ns > 0) {
            bits &= ~S5L8702_ATA_IRQ_ATADEV;
            dp.irq_pending |= S5L8702_ATA_IRQ_ATADEV;
            dp.nirq_delayed++;
            timer_mod(dp.irq_timer, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) +
                      dp.devirq_delay_ns);
            dp_log("IRQ MODEL: ATADEV_IRQ (bit 2) after CMD 0x%02x %s "
                   "deferred %" PRId64 " ms (ASSUMPTION)", dp.cur_cmd,
                   dp_cmd_name(dp.cur_cmd), dp.devirq_delay_ns / 1000000);
        }
        s->reg[S5L8702_ATA_IRQSTAT / 4] |= bits;""")

# 7. timer callback, placed right before ipod_classic_ata_set_irq
sub("""static void ipod_classic_ata_set_irq(void *opaque, int n, int level)
{""", """static void dp_irq_timer_cb(void *opaque)
{
    IPodClassicATAState *s = opaque;

    if (dp.irq_pending) {
        s->reg[S5L8702_ATA_IRQSTAT / 4] |= dp.irq_pending;
        dp_log("IRQ MODEL: deferred ATA_IRQ bits 0x%02x latched now "
               "(mask=0x%02x)", dp.irq_pending,
               s->reg[S5L8702_ATA_IRQMASK / 4]);
        dp.irq_pending = 0;
        ipod_classic_ata_update_irq(s);
    }
}

static void ipod_classic_ata_set_irq(void *opaque, int n, int level)
{""")

# 8. log IRQ mask writes (first 40, then only values other than 0/1)
sub("""    case S5L8702_ATA_IRQMASK:
        s->reg[offset / 4] = value;
        ipod_classic_ata_update_irq(s);
        break;""", """    case S5L8702_ATA_IRQMASK:
        dp.nmask_writes++;
        if (dp.log && ((dp.nmask_writes <= 40 && value != dp.last_irqmask) ||
                       (value & ~1u))) {
            dp_log("REG ATA_IRQ_MASK = 0x%02x (write #%" PRIu64 ", last CMD "
                   "0x%02x %s, pending ATA_IRQ=0x%02x)%s", (unsigned)value,
                   dp.nmask_writes, dp.cur_cmd, dp_cmd_name(dp.cur_cmd),
                   s->reg[S5L8702_ATA_IRQSTAT / 4],
                   (value & S5L8702_ATA_IRQ_ATADEV) ?
                   "  <-- waits for the DEVICE interrupt (bit 2)" : "");
        }
        dp.last_irqmask = value;
        s->reg[offset / 4] = value;
        ipod_classic_ata_update_irq(s);
        break;""")

# 9. reset clears pending deferred interrupts
sub("""    s->dma_cb = NULL;
    s->dma_cur = 0;
    s->dma_left = 0;
    dp_push(&s->bus.ifs[0]);""", """    s->dma_cb = NULL;
    s->dma_cur = 0;
    s->dma_left = 0;
    dp.irq_pending = 0;
    if (dp.irq_timer) {
        timer_del(dp.irq_timer);
    }
    dp_push(&s->bus.ifs[0]);""")

open(path, "w").write(src)
print("ok")

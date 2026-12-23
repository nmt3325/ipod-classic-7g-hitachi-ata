/* Run RepriseOS's usb-helper disk-layout validation on a disk image.
 *
 * usb-helper/layout.c (file_layout_ok) is compiled UNMODIFIED from the
 * RepriseOS checkout.  The outer-layout probe that fills struct disk_layout
 * (MBR read, then the FAT32 boot sector at start * 1/2/4/8 512-byte units) is
 * re-implemented here following usb-helper/main.c read_outer_layout()
 * (RepriseOS 141d73af), with ata_read_sectors() replaced by pread() on the
 * image.  Nested (iPod-in-partition) layouts are not handled.
 *
 * Build:  cc -O0 -I40_src/repriseos/usb-helper -o /tmp/reprise_layout_check \
 *            50_analysis/reprise_layout_check.c 40_src/repriseos/usb-helper/layout.c
 * Usage:  reprise_layout_check <image> <total 512-byte sectors>
 * Read-only: the image is opened O_RDONLY.
 */
#include <fcntl.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "layout.h"

static int fd;
static struct disk_layout layout;

static int read512(uint64_t lba, uint8_t *out)
{
    ssize_t n = pread(fd, out, 512, (off_t)(lba * 512));
    return n == 512 ? 0 : -1;
}

static const char *names[] = {
    "OK", "DISK_SECTOR_SIZE", "MBR_READ", "MBR_SIGNATURE", "NO_FAT32",
    "MULTIPLE_FAT32", "BOOT_SECTOR_READ", "SECTOR_SIZE", "PARTITION_BOUNDS",
    "BOOT_SECTOR_LOCATION", "FAT_GEOMETRY", "FAT_SIGNATURE", "CLUSTER_COUNT",
    "FAT_CAPACITY", "ROOT_CLUSTER", "OTHER_PARTITION_BOUNDS", "PARTITION_OVERLAP",
    "CLUSTER_SIZE", "RESERVED_SECTORS", "FAT_COUNT", "FAT_SIZE", "VOLUME_BOUNDS",
    "DATA_REGION", "ROOT_ENTRIES", "FAT16_VOLUME", "FAT16_SIZE", "FAT_VERSION",
    "APPLE_PARTITION_MAP",
};

int main(int argc, char **argv)
{
    if (argc != 3) {
        fprintf(stderr, "usage: %s <image> <total-512B-sectors>\n", argv[0]);
        return 2;
    }
    fd = open(argv[1], O_RDONLY);
    if (fd < 0) {
        perror(argv[1]);
        return 2;
    }
    uint64_t total = strtoull(argv[2], NULL, 0);
    memset(&layout, 0, sizeof(layout));
    if (read512(0, layout.sectors[0])) {
        layout.error = LAYOUT_MBR_READ;
    } else {
        layout.mask |= 1;
        const uint8_t *mbr = layout.sectors[0];
        if (mbr[510] != 0x55 || mbr[511] != 0xaa)
            layout.error = LAYOUT_MBR_SIGNATURE;
        unsigned scale = 0, fat_slot = 0;
        for (unsigned i = 0; i < 4 && !scale && !layout.error; ++i) {
            const uint8_t *e = mbr + 446 + i * 16;
            uint32_t start = le32(e + 8), count = le32(e + 12);
            printf("MBR entry %u: type=0x%02x start=%" PRIu32 " count=%" PRIu32 "\n",
                   i + 1, e[4], start, count);
            if (e[4] != 0x0b && e[4] != 0x0c)
                continue;
            if (!start || !count || (uint64_t)start + count > total) {
                layout.error = LAYOUT_PARTITION_BOUNDS;
                layout.failed_partition = i + 1;
                break;
            }
            for (unsigned mult = 1; mult <= 8; mult <<= 1) {
                if (((uint64_t)start + count) * mult > total) {
                    printf("  probe x%u: beyond the disk end (PROBE_BOUNDS)\n", mult);
                    continue;
                }
                layout.lba[i] = start * mult;
                if (read512(start * (uint64_t)mult, layout.sectors[i + 1])) {
                    printf("  probe x%u lba=%" PRIu64 ": read failed\n", mult,
                           start * (uint64_t)mult);
                    continue;
                }
                layout.mask |= 1u << (i + 1);
                const uint8_t *v = layout.sectors[i + 1];
                unsigned bytes = v[11] | ((unsigned)v[12] << 8);
                int ok = v[510] == 0x55 && v[511] == 0xaa && bytes >= 512 &&
                         bytes <= 4096 && !(bytes & (bytes - 1));
                printf("  probe x%u lba=%" PRIu64 ": sig=%02x%02x bytes/sector=%u -> %s\n",
                       mult, start * (uint64_t)mult, v[510], v[511], bytes,
                       ok ? "boot sector found" : "no");
                if (ok) {
                    scale = mult;
                    layout.partition_scale = mult;
                    fat_slot = i + 1;
                    break;
                }
            }
        }
        if (scale) {
            for (unsigned i = 0; i < 4; ++i) {
                const uint8_t *e = mbr + 446 + i * 16;
                uint32_t start = le32(e + 8), count = le32(e + 12);
                if (!count || !start || ((uint64_t)start + count) * scale > total)
                    continue;
                layout.lba[i] = start * scale;
                if (i + 1 == fat_slot)
                    continue;
                if (!read512(start * (uint64_t)scale, layout.sectors[i + 1]))
                    layout.mask |= 1u << (i + 1);
            }
        }
    }
    uint64_t start = 0, end = 0;
    unsigned bytes = 0;
    bool ok = file_layout_ok(&layout, total, &start, &end, &bytes);
    printf("partition_scale=%u\n", layout.partition_scale);
    printf("file_layout_ok=%d error=%u (%s) failed_partition=%u\n", ok, layout.error,
           layout.error < sizeof names / sizeof names[0] ? names[layout.error] : "?",
           layout.failed_partition);
    if (ok)
        printf("data volume: start=%" PRIu64 " end=%" PRIu64 " (512-byte units), "
               "FAT sector size=%u\n", start, end, bytes);
    close(fd);
    return ok ? 0 : 1;
}

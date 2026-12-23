/*
 * Runs RepriseOS's own drive classifier (payload/rvx/storage.c,
 * rvx_storage_is_flash) on the two IDENTIFY dumps, unmodified.
 *
 * Build/run (from the investigation root):
 *   cc -O0 -I40_src/repriseos/payload -o /tmp/reprise_storage_check \
 *      50_analysis/reprise_storage_check.c 40_src/repriseos/payload/rvx/storage.c
 *   /tmp/reprise_storage_check 10_hitachi/ata/identify_info.bin \
 *      20_iflash/ata/identify_info.bin
 *
 * identify_info.bin as written by Rockbox's debug menu has every word
 * byte-swapped to big-endian (see identify_compare.py), so the words are
 * reassembled high byte first here.
 */
#include <stdint.h>
#include <stdio.h>

int rvx_storage_is_flash(const uint16_t *identify);

int main(int argc, char **argv)
{
    for (int a = 1; a < argc; a++) {
        unsigned char raw[512];
        uint16_t w[256];
        FILE *f = fopen(argv[a], "rb");
        if (!f || fread(raw, 1, 512, f) != 512) {
            fprintf(stderr, "%s: cannot read 512 bytes\n", argv[a]);
            return 1;
        }
        fclose(f);
        for (int i = 0; i < 256; i++)
            w[i] = (uint16_t)((raw[2 * i] << 8) | raw[2 * i + 1]);
        char model[41];
        for (int i = 0; i < 20; i++) {
            model[2 * i] = (char)(w[27 + i] >> 8);
            model[2 * i + 1] = (char)w[27 + i];
        }
        model[40] = 0;
        printf("%s\tmodel='%s'\tw0=0x%04x w83=0x%04x w163=0x%04x w168=0x%04x "
               "w169=0x%04x w217=0x%04x\trvx_storage_is_flash=%d (%s)\n",
               argv[a], model, w[0], w[83], w[163], w[168], w[169], w[217],
               rvx_storage_is_flash(w),
               rvx_storage_is_flash(w) ? "treated as FLASH adapter"
                                       : "treated as HARD DISK");
    }
    return 0;
}

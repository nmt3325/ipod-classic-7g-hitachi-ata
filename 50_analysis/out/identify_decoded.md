# IDENTIFY DEVICE: decoded comparison

Source files: Hitachi=`10_hitachi/ata/identify_info.bin`, iFlash=`20_iflash/ata/identify_info.bin`

Both dumps were taken by Rockbox **after** its own SET FEATURES sequence, so the
'selected/enabled' bits (w63/w88 high byte, w85-w87, w91) reflect Rockbox's choices,
not the power-on defaults.

| item | Hitachi | iFlash | Toshiba MK1634GAL (public spec, not a dump) |
|---|---|---|---|
| model (w27-46) | Hitachi HTC368040H5CE00 | iFlash-Platform iPod Adapters | TOSHIBA MK1634GAL (spec sheet) |
| firmware (w23-26) | HM4VA60D | iFlash85 |  |
| serial (w10-19) | HCE200FBLL0AYA | 4216D285 |  |
| w0 general config | 0x045a (fixed(obsolete)) | 0x045a (fixed(obsolete)) |  |
| CHS w1/w3/w6 | 16383/16/63 | 3866/16/63 |  |
| LBA28 sectors w60-61 | 78,140,160 | 3,897,344 | 312,581,808 LBA (needs LBA48: > 268,435,455) |
| LBA48 sectors w100-103 | 78,140,160 | 3,897,344 |  |
| capacity (decimal GB) | 40.01 GB | 2.00 GB |  |
| w47 multiple max | 0x8010 (max 16 sectors) | 0x2001 (max 1 sectors) |  |
| w49 capabilities | 0x0f00 (DMA, LBA, IORDY can be disabled, IORDY) | 0x6c61 (IORDY can be disabled, IORDY, Standby timer std) |  |
| w50 | 0x4000 | 0x7368 |  |
| w53 validity | 0x0007 (w54-58 valid, w64-70 valid, w88 valid) | 0x7466 (w64-70 valid, w88 valid) |  |
| w59 multiple setting | 0x0100 (valid, 0 sectors) | 0x0101 (valid, 1 sectors) |  |
| w63 MWDMA | 0x0007 (MW0, MW1, MW2) | 0x0007 (MW0, MW1, MW2) |  |
| w64 PIO | 0x0003 (PIO3, PIO4) | 0x2020 (-) |  |
| w65-68 cycle ns | 120/120/120/120 | 8224/8224/8224/120 |  |
| w80 major version | 0x00fc (ATA-2, ATA-3, ATA-4, ATA-5, ATA-6, ATA-7) | 0x01fe (ATA-1, ATA-2, ATA-3, ATA-4, ATA-5, ATA-6, ATA-7, ATA-8) |  |
| w81 minor version | 0x0000 | 0x0600 |  |
| w82 supported | 0x7069 (SMART, Power mgmt, Write cache, Look-ahead, WRITE BUFFER, READ BUFFER, NOP) | 0x8801 (SMART) |  |
| w83 supported | 0x7408 (APM, LBA48, FLUSH CACHE (mandatory), FLUSH CACHE EXT) | 0x5004 (CFA, FLUSH CACHE (mandatory)) |  |
| w84 supported ext | 0x6002 (SMART self-test, IDLE IMMEDIATE w/ UNLOAD) | 0x4000 (-) |  |
| w85 enabled | 0x7069 (SMART, Power mgmt, Write cache, Look-ahead, WRITE BUFFER, READ BUFFER, NOP) | 0x8800 (-) |  |
| w86 enabled | 0x3408 (APM, LBA48, FLUSH CACHE EXT, FLUSH CACHE) | 0x5000 (FLUSH CACHE) |  |
| w87 default | 0x6002 (SMART self-test, IDLE IMMEDIATE w/ UNLOAD) | 0x4000 (-) |  |
| w88 Ultra DMA | 0x0407 (UDMA0 supported, UDMA1 supported, UDMA2 supported, UDMA2 SELECTED) | 0x043f (UDMA0 supported, UDMA1 supported, UDMA2 supported, UDMA3 supported, UDMA4 supported, UDMA5 supported, UDMA2 SELECTED) | PATA (ZIF), 100 MB/s = Ultra DMA mode 5 |
| w91 APM level | 0x4080 | 0x0000 |  |
| w93 reset/cable | 0x0000 (-) | 0x0000 (-) |  |
| w94 AAM | 0x0000 | 0x0000 |  |
| w106 sector size | 0x0000 (not reported) | 0x0000 (not reported) | 512 B host / 4096 B disk (brief spec: 'Bytes per sector (HOST) 512, (DISK) 4096') |
| w117-118 logical sector | 0 words | 0 words |  |
| w128 security | 0x0000 | 0x0000 |  |
| w217 rotation | 0 | 0 | 4200 rpm |
| w255 integrity | 0xd6a5 (valid) | 0x0000 (no signature (w255 low byte 0x00 != 0xA5)) |  |

Other public Toshiba MK1634GAL data: buffer 8 MB; 3.3 V +/-5 %; spin-up 1.8 W max, R/W 0.8 W, standby 0.1 W.

## Words that differ

| word | Hitachi | iFlash | meaning |
|---|---|---|---|
| 1 | 0x3fff | 0x0f1a | Cylinders (obsolete CHS) |
| 4 | 0x7e00 | 0x0000 |  |
| 5 | 0x0200 | 0x0240 |  |
| 7 | 0x0000 | 0x003b |  |
| 8 | 0x0000 | 0x7800 |  |
| 10 | 0x2020 | 0x3432 | Serial number (10-19) |
| 11 | 0x2020 | 0x3136 | (cont. of w10) |
| 12 | 0x2020 | 0x4432 | (cont. of w10) |
| 13 | 0x4843 | 0x3835 | (cont. of w10) |
| 14 | 0x4532 | 0x2020 | (cont. of w10) |
| 15 | 0x3030 | 0x2020 | (cont. of w10) |
| 16 | 0x4642 | 0x2020 | (cont. of w10) |
| 17 | 0x4c4c | 0x2020 | (cont. of w10) |
| 18 | 0x3041 | 0x2020 | (cont. of w10) |
| 19 | 0x5941 | 0x2020 | (cont. of w10) |
| 20 | 0x0003 | 0x0001 | Buffer type (retired) |
| 21 | 0x012a | 0x0010 | Buffer size (retired, 512B units) |
| 23 | 0x484d | 0x6946 | Firmware revision (23-26) |
| 24 | 0x3456 | 0x6c61 | (cont. of w23) |
| 25 | 0x4136 | 0x7368 | (cont. of w23) |
| 26 | 0x3044 | 0x3835 | (cont. of w23) |
| 27 | 0x4869 | 0x6946 | Model number (27-46) |
| 28 | 0x7461 | 0x6c61 | (cont. of w27) |
| 29 | 0x6368 | 0x7368 | (cont. of w27) |
| 30 | 0x6920 | 0x2d50 | (cont. of w27) |
| 31 | 0x4854 | 0x6c61 | (cont. of w27) |
| 32 | 0x4333 | 0x7466 | (cont. of w27) |
| 33 | 0x3638 | 0x6f72 | (cont. of w27) |
| 34 | 0x3034 | 0x6d20 | (cont. of w27) |
| 35 | 0x3048 | 0x6950 | (cont. of w27) |
| 36 | 0x3543 | 0x6f64 | (cont. of w27) |
| 37 | 0x4530 | 0x2041 | (cont. of w27) |
| 38 | 0x3020 | 0x6461 | (cont. of w27) |
| 39 | 0x2020 | 0x7074 | (cont. of w27) |
| 40 | 0x2020 | 0x6572 | (cont. of w27) |
| 41 | 0x2020 | 0x7320 | (cont. of w27) |
| 47 | 0x8010 | 0x2001 | READ/WRITE MULTIPLE max sectors |
| 48 | 0x0000 | 0x6946 | Trusted computing / reserved |
| 49 | 0x0f00 | 0x6c61 | Capabilities |
| 50 | 0x4000 | 0x7368 | Capabilities 2 |
| 51 | 0x0200 | 0x2d50 | PIO timing mode (obsolete) |
| 52 | 0x0000 | 0x6c61 | DMA timing mode (obsolete) |
| 53 | 0x0007 | 0x7466 | Field validity |
| 54 | 0x3fff | 0x0f1a | Current cylinders |
| 57 | 0xfc10 | 0x7660 | Current capacity in sectors (57-58) |
| 58 | 0x00fb | 0x003b | (cont. of w57) |
| 59 | 0x0100 | 0x0101 | Multiple sector setting |
| 60 | 0x5300 | 0x7800 | LBA28 user addressable sectors (60-61) |
| 61 | 0x04a8 | 0x003b | (cont. of w60) |
| 62 | 0x0000 | 0x797a | Single-word DMA (obsolete) |
| 64 | 0x0003 | 0x2020 | PIO modes supported (bit0=PIO3, bit1=PIO4) |
| 65 | 0x0078 | 0x2020 | Min MWDMA cycle time (ns) |
| 66 | 0x0078 | 0x2020 | Recommended MWDMA cycle time (ns) |
| 67 | 0x0078 | 0x2020 | Min PIO cycle w/o IORDY (ns) |
| 80 | 0x00fc | 0x01fe | Major version (ATA-n support bits) |
| 81 | 0x0000 | 0x0600 | Minor version |
| 82 | 0x7069 | 0x8801 | Command set supported 1 |
| 83 | 0x7408 | 0x5004 | Command set supported 2 |
| 84 | 0x6002 | 0x4000 | Command set/feature supported extension |
| 85 | 0x7069 | 0x8800 | Command set enabled 1 |
| 86 | 0x3408 | 0x5000 | Command set enabled 2 |
| 87 | 0x6002 | 0x4000 | Command set/feature default |
| 88 | 0x0407 | 0x043f | Ultra DMA modes |
| 91 | 0x4080 | 0x0000 | Current APM level |
| 100 | 0x5300 | 0x7800 | LBA48 user addressable sectors (100-103) |
| 101 | 0x04a8 | 0x003b | (cont. of w100) |
| 129 | 0x000b | 0x0000 |  |
| 131 | 0x0310 | 0x0000 |  |
| 148 | 0x4004 | 0x0000 |  |
| 149 | 0x4000 | 0x0000 |  |
| 154 | 0x8af5 | 0x0000 |  |
| 155 | 0x4545 | 0x0000 |  |
| 159 | 0x0001 | 0x0000 |  |
| 163 | 0x0000 | 0x0012 |  |
| 210 | 0x0064 | 0x0000 |  |
| 213 | 0x04b0 | 0x0000 |  |
| 255 | 0xd6a5 | 0x0000 | Integrity word (checksum/0xA5) |

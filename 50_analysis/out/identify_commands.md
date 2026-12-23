# Commands implied by each IDENTIFY image

What a drive that follows ATA/ATAPI-7 would do with each command, derived only from
its IDENTIFY words ('abort' = the device returns ERR with ABRT).  The iFlash image
contains garbage in words 48-53 and is evidently not enforced by its firmware, so its
column is what it *claims*, not necessarily what it does.  The Hitachi is a real drive
and is expected to enforce its claims.

| command | Hitachi | iFlash |
|---|---|---|
| SET FEATURES xfer PIO3/PIO4 | PIO3:yes PIO4:yes | PIO3:no PIO4:no |
| SET FEATURES xfer MWDMA0-2 | MW0,MW1,MW2 | MW0,MW1,MW2 |
| SET FEATURES xfer UDMA0-6 | U0,U1,U2 | U0,U1,U2,U3,U4,U5 |
|   (w53 bit2 says w88 valid) | yes | yes |
| SET FEATURES 0x02/0x82 write cache | yes | abort |
| SET FEATURES 0xAA/0x55 look-ahead | yes | abort |
| SET FEATURES 0x05/0x85 APM | yes | abort |
| SET FEATURES 0x42/0xC2 AAM | abort | abort |
| SET FEATURES 0x06/0x86/0x07 PUIS | abort | abort |
| SMART (0xB0) READ DATA/RETURN STATUS | yes | yes |
| SMART READ LOG 0x01 (error log) | abort | abort |
| SMART self-test / log 0x06 | yes | abort |
| READ LOG EXT (0x2F, GPL) | abort | abort |
| 48-bit commands (0x24/0x25/0x34/0x35/0xEA...) | yes | abort |
| FLUSH CACHE EXT (0xEA) | yes | abort |
| Power mgmt (0xE0-0xE6) | yes | not advertised |
| IDLE IMMEDIATE w/ UNLOAD | yes | no |
| HPA (0xF8/0xF9, 0x27/0x37) | abort | abort |
| Security (0xF1-0xF6, e.g. FREEZE LOCK) | abort | abort |
| DCO (0xB1) | abort | abort |
| DOWNLOAD MICROCODE (0x92) | abort | abort |
| CFA feature set | no | yes |
| READ/WRITE MULTIPLE max | 16 | 1 |

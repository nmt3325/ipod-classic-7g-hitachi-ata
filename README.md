# iPod classic 第7世代 × 日立 HTC368040H5CE00 調査一式（README）

iPod classic 第7世代（Late 2009、MC297J/A）に日立 HTC368040H5CE00（Travelstar C3K80、40 GB）を載せると、Rockbox 4.0 は起動するのに純正OS（retailOS）では赤い×印が出る。このディレクトリには、その原因をソフトウェアだけで調べたときのデータ・スクリプト・結果をまとめてある。

- 場所：korakuen `/home/denken/ipod7g-hitachi-investigation/`（以下 `$ROOT`。コマンドはすべて `$ROOT` で実行する）
- 作成日：2026-12-22（JST）
- 改訂：第2版（2026-12-22）。初版の「公開のエミュレーターは第7世代の純正OSを動かせない」は誤りだった。公開フォーク（mica-angeli／smspiegel の qemu-ipod-classic）での再試験、Apple の IPSW との照合、ONB の Ghidra 解析データの比較を加えた（REPORT §0.1、§7.3、§9.6、§12.4、付録F–H）。
- 改訂：**第3版**：実機 iPod classic 7G 上の emCORE v0.2.3 r859（HDD/NOR 書き込みゼロの読み取り専用操作）により S5L8720 ハードウェア AES（GID 鍵）で 2.0.4 `aupd`（41 EFI PE32）と `osos` を復号・全命令監査し、赤い×印（`bdhw`）の根本原因（ONB `Ata.efi` および完全同一コードベースの `osos` `Ide1` に共通する 5 つの ATA 初期化バグ）を確定した（REPORT §0.0・§13）。復号バイナリや Apple ファームウェアは配布用 tar・Seafile に一切含めない。Seafile の `emcore-tools/` には自作の非 Apple 解析スクリプトと emCORE（通常版／完全読み取り専用ノーマウント版）を配置した。
- 結論と根拠：`REPORT.md`（要約は §0、実機テストは §11、対策・RepriseOS・エミュレーションの進め方は §12）

## 0. 安全上の約束（この調査で守ったこと）

- 実機（HDD・NOR）には一度も書き込んでいない。iPod に接続して操作するコマンドは、ここには一つもない。
- エミュレーターはディスクイメージを `-snapshot` で開くので、イメージファイルも変更されない。
- Mac から転送した原本は `01_original/` に置いて書き込み禁止にし、解析には `10_hitachi/`・`20_iflash/` のコピーを使った。
- Apple のファームウェアを含むファイル（§2 の「tar に含めない」）は、配布用の tar に入れていない。
- Apple の OS をフォーク版で動かすための入力（復号した osos など）は作っていない。作り方（`60_emulation/forks/INPUTS.md`）は、読み出しと RAM 上の復号だけで、NOR と HDD には書き込まない。

## 1. 最初に読むもの

| ファイル | 内容 |
|---|---|
| `REPORT.md` | 調査報告（目次・§0–§13・付録A–H）。`90_report/build_report.py` で原稿と解析結果から生成する |
| `README.md` | このファイル（構成・来歴・再現手順・ハッシュ） |
| `MANIFEST.sha256` | 成果物の SHA-256 一覧（範囲は §7） |
| `90_report/sources.tsv` | 参照したリポジトリ・コミット・Web 資料（日付・用途つき、49件。S33–S49 は第2版で追加） |
| `60_emulation/runs/RESULTS.md` | エミュレーション29ケースの結果表（`summarize_runs.py` で生成。REPORT 付録B と同じ） |
| `60_emulation/forks/RESULTS-fork.md` | フォーク版エミュレーターでの結果（Rockbox の29ケース＋割り込みの K1–K8。Apple 系の4構成は入力がないので SKIPPED。REPORT 付録F と同じ） |
| `60_emulation/forks/INPUTS.md` | Apple の OS（純正 2.0.4／2.0.5、RepriseOS）をフォーク版で動かすための入力の作り方（読み出しと RAM 上の復号だけ） |

## 2. ディレクトリ構成

| パス | 内容 | 配布用 tar |
|---|---|---|
| `00_transfer/` | Mac→korakuen 転送の記録：`iPod-Hitach-transfer.tar`（304,721,920 B）と `.sha256`、Mac 側の SHA-256 一覧（`mac-full-sha256.txt` 1,036件／`mac-transfer-sha256.txt` 953件／`mac-excluded-sha256.txt` 83件）、korakuen 側の再計算（`korakuen-received-sha256.txt`）、照合ログ（`korakuen-verify.log`、953/953 OK） | 一覧とログだけ（tar 本体は含めない） |
| `01_original/iPod-Hitach/` | 転送した原本（読み取り専用）：`hitach/`、`hitachi-before-firmware-reconstruction-20261222-015203/`、`iflash/` | 含めない |
| `10_hitachi/ata/` | 日立の IDENTIFY（`identify_info.bin`）と SMART（`smart_data.bin`／`.txt`）。Rockbox のデバッグメニューで取得したもの | 含める |
| `10_hitachi/disk/` | 再構築前のブロック0（`first-block.img`）、再構築後のブロック0（`reconstructed-first-block.img`）、再構築前の 64 MiB ファームウェア領域（`firmware-64MiB.img`）、旧データ領域の先頭 1 MiB（`data-first-1MiB.img`）、旧データ領域のファイル一覧（`file-manifest.tsv`） | ブロック0の2つだけ |
| `20_iflash/ata/` | iFlash Quad の IDENTIFY と SMART | 含める |
| `20_iflash/disk/` | iFlash のブロック0（`first-block.img`）と 192 MiB ファームウェア領域（`firmware-192MiB.img`。日立にも書き戻したもの） | ブロック0だけ |
| `30_reference/rockbox-v4.0-final/` | 比較に使った Rockbox v4.0（タグ `v4.0-final`）のソース6本。ファイル名はパスの `/` を `_` に置き換えたもの | 含める |
| `30_reference/ipsw/` | archive.org から取得した Apple の IPSW（`iPod_35.2.0.4.ipsw`、`iPod_38.2.0.5.ipsw`）と、そこから展開した `extracted/`（`Firmware-35.9.0.4`、`Firmware-38.9.0.5`、`manifest.plist`）。§4.10 | 含めない（再取得できる） |
| `40_src/` | 取得したリポジトリ9つ（第2版で qemu-ipod-classic のフォーク2つを追加。コミットは §5 と `90_report/sources.tsv`）。`rockbox` は浅いクローン | 含めない（再取得できる） |
| `50_analysis/` | 解析スクリプトと出力（`out/`）。RepriseOS の判定コードを実データで動かすプログラムと修正パッチを含む。第2版で `ipsw_compare.py`（IPSW との照合）と `onb_sarif_scan.py`（ONB の Ghidra 解析データの比較）を追加 | 含める |
| `60_emulation/` | QEMU の改変パッチ（`patches/`）、ビルドログ、イメージ作成・実行・集計のスクリプト、29ケースの結果（`runs/`：画面写真・ATA ログ・環境） | `qemu-src/`・`qemu-build/`・`images/*.img`・`images/stage/` 以外を含める |
| `60_emulation/forks/` | 第2版のフォーク版での再試験（§4.9）：移植したパッチ（`patches/qemu-drive-profile-fork.patch`、`patches/add_irq_model.py`）、ビルドログ、実行・集計のスクリプト（`run_case_fork.sh`、`run_matrix_fork.sh`、`summarize_fork.py`）、Apple 系の入力を作る道具（`extract_fw_entry.py`、`wrap_body.py`、`make_sysinfo.py`、`INPUTS.md`）、結果（`RESULTS-fork.md`／`.tsv`、`runs-<OS>/<ケース>/`）。`smspiegel-src/`（フォークのクローンにパッチを当てたもの）と `smspiegel-build/`（ビルド成果物）もここにある | `smspiegel-src/`・`smspiegel-build/`・`inputs/`・`__pycache__/` 以外を含める |
| `90_report/` | 報告書の原稿（`REPORT_part1–3.md`）、`build_report.py`、`sources.tsv` とそれを作る `make_sources_tsv.py`、`make_manifest.sh`（MANIFEST の作成）、`make_dist_tar.sh`（配布用 tar の作成） | 含める |
| `dist/` | 配布用 tar（`ipod7g-hitachi-investigation-report-20261222.tar.gz`）とその `.sha256` | — |

tar に含めないもの：Apple のファームウェアを含むファイル（`10_hitachi/disk/firmware-64MiB.img`・`data-first-1MiB.img`、`20_iflash/disk/firmware-192MiB.img`、それらを埋め込んだ `60_emulation/images/*.img`）、原本（`01_original/`）、再取得できるソース（`40_src/`・`qemu-src/`）、ビルド成果物（`qemu-build/`）、転送用の tar 本体、旧データ領域のファイル一覧（`file-manifest.tsv`、報告では使っていない）。第2版で加えたものでは、Apple の IPSW とそこから展開したファイル（`30_reference/ipsw/`）、フォークのソースとビルド成果物（`60_emulation/forks/smspiegel-src/`・`smspiegel-build/`）、Apple 系の入力の置き場所（`60_emulation/forks/inputs/`。今は空で、作った場合も含めない）、Python のキャッシュ（`__pycache__/`）。`make_dist_tar.sh` は、これらのパスや `.ipsw`・`.img1` などの名前が一覧に入っていたら、tar を作らずに止まる。

## 3. 来歴

### 3.1 転送

1. Mac の `/Users/nmt3325/Documents/iPod-Hitach`（1,036ファイル）の SHA-256 を Mac 上で計算した（`mac-full-sha256.txt`）。
2. macOS が作るファイル（`._*`・`.DS_Store` など）83件を除いた953件を tar にまとめて転送した。tar の SHA-256 は `f8cc35d2e03bc11eb9b616089663cc45a367d9d43a997177536e79c596dbb59e`。
3. korakuen で tar の SHA-256 を確かめてから展開し、953件すべての SHA-256 を再計算して Mac 側の一覧と照合した（953/953 一致、`korakuen-verify.log`）。展開先が `01_original/iPod-Hitach/`（読み取り専用）。

### 3.2 解析用コピーと原本の対応（SHA-256 が原本と一致することを確認済み）

| コピー | 原本（`01_original/iPod-Hitach/` 以下） | SHA-256（先頭16桁） |
|---|---|---|
| `10_hitachi/ata/identify_info.bin` | `hitach/identify_info.bin` | 201dd29f8388c82f |
| `10_hitachi/ata/smart_data.bin` | `hitach/smart_data.bin` | 8b503eb34840dac5 |
| `10_hitachi/ata/smart_data.txt` | `hitach/smart_data.txt` | 11a040ed51229ec5 |
| `10_hitachi/disk/first-block.img` | `hitachi-before-firmware-reconstruction-20261222-015203/first-block.img` | 823871526218f338 |
| `10_hitachi/disk/reconstructed-first-block.img` | 同 `reconstructed-first-block.img` | ed188804e61cda9c |
| `10_hitachi/disk/firmware-64MiB.img` | 同 `firmware-64MiB.img` | 8e7c1f39840ed0a5 |
| `10_hitachi/disk/data-first-1MiB.img` | 同 `data-first-1MiB.img` | 6be86e69c20a7c5d |
| `10_hitachi/disk/file-manifest.tsv` | 同 `file-manifest.tsv` | ec9ca5e5b052e66f |
| `20_iflash/ata/identify_info.bin` | `iflash/identify_info.bin` | 6421b9c6bbe4d0f3 |
| `20_iflash/ata/smart_data.bin` | `iflash/smart_data.bin` | 094504612e7bba4b |
| `20_iflash/ata/smart_data.txt` | `iflash/smart_data.txt` | 2b87c051128356f3 |
| `20_iflash/disk/first-block.img` | `iflash/iflash-quad-firmware-backup-20261222/first-block.img` | a303f53ee816660d |
| `20_iflash/disk/firmware-192MiB.img` | `iflash/iflash-quad-firmware-backup-20261222/firmware-192MiB.img` | 3675164912049e21 |

エミュレーションのデータ領域に入れた `.rockbox` は、`01_original/iPod-Hitach/hitachi-before-firmware-reconstruction-20261222-015203/data-files/.rockbox`（ユーザーの Rockbox 4.0）から macOS の付随ファイルを除いてコピーした。

### 3.3 作業環境

korakuen：Ubuntu 24.04.3 LTS（x86_64、Linux 7.0.0-30-generic）、clang 18.1.3、Python 3.12.3、ninja 1.11.1、dosfstools 4.2（mkfs.fat）、mtools 4.0.43、git 2.43.0。QEMU のビルドに使ったライブラリ：libsdl2-dev 2.30.0、libglib2.0-dev 2.80.0、libpixman-1-dev 0.42.2、libssl-dev 3.0.13。フォーク版（§4.9）も同じ道具と同じ `configure` のオプションでビルドした。

## 4. 再現手順

### 4.0 前提

- §3.3 の道具が必要。QEMU の `configure` は meson 1.2.3 と subprojects（keycodemapdb、berkeley-softfloat-3、berkeley-testfloat-3）をダウンロードするので、ネットワークが必要。
- 次の処理は、tar に含めていないファイルを使うので、korakuen の `$ROOT`（または元の Mac のフォルダから同じ配置に戻したもの）でしか動かない：`disk_compare.py`（ファームウェア領域）、`build_images.sh`（192 MiB ファームウェア領域と `.rockbox`）、それに続くエミュレーション、`run_reprise_layout_check.sh`。
- tar を展開しただけの環境で動くのは、`identify_compare.py`、`smart_parse.py`、`summarize_runs.py`、`summarize_fork.py`、`run_reprise_storage_fix_test.sh` と `onb_sarif_scan.py`（RepriseOS を `40_src/repriseos` に取得すれば）、`build_report.py`。
- 第2版で加えたもののうち、`ipsw_compare.py`（ユーザーのファームウェア領域と IPSW）と `run_matrix_fork.sh`（§4.4 のイメージ）も、tar に含めていないファイルを使う。Apple 系の OS をフォーク版で動かすには、さらに実機で復号した入力が要る（`60_emulation/forks/INPUTS.md`）。

### 4.1 IDENTIFY・SMART・ディスク構造の比較

```bash
python3 50_analysis/identify_compare.py   # → 50_analysis/out/identify_words.tsv, identify_decoded.md, identify_commands.md
python3 50_analysis/smart_parse.py        # → 50_analysis/out/smart_compare.md
python3 50_analysis/disk_compare.py       # → 50_analysis/out/disk_compare.md, disk_compare.json
```

### 4.2 ソースの取得（`40_src/`）

```bash
mkdir -p 40_src && cd 40_src
git clone https://github.com/davidmonterocrespo24/qemu-ipod-classic.git && git -C qemu-ipod-classic checkout 1c33be87c7e97b56053142ae9d7f0686feaed504
git clone https://github.com/lemonjesus/qemu-ipod-nano.git          && git -C qemu-ipod-nano checkout 782d75f1619506fb002d5816ff3cee4e20c50e8f
git clone https://github.com/Rockbox/rockbox.git                     && git -C rockbox checkout 02b417223694d4b04beb4bb04d87760923e8091a
git clone https://github.com/RepriseOS/repriseos.git                 && git -C repriseos checkout 141d73af0214ff62f63ccfb330a406018dd15127
git clone https://github.com/RepriseOS/installer.git repriseos-installer && git -C repriseos-installer checkout 9bffe8912c13fce5edffff7259770e3c33d91028
git clone https://github.com/freemyipod/wInd3x.git                   && git -C wInd3x checkout 3c0f2a6f36424cfa9d6ba5826e9461c45bd551f9
git clone https://github.com/giek2000/ipod-classic-firmware-research.git && git -C ipod-classic-firmware-research checkout 2b916dc452f869d59b1819e5c2b0b06a172eddb2
# 第2版で追加：qemu-ipod-classic の公開フォーク（7G 対応）
git clone https://github.com/mica-angeli/qemu-ipod-classic.git qemu-ipod-classic-mica-angeli && git -C qemu-ipod-classic-mica-angeli checkout 8eedfb97a6954efbc4cb53274aa62935ca809abe
git clone https://github.com/smspiegel/qemu-ipod-classic.git qemu-ipod-classic-smspiegel     && git -C qemu-ipod-classic-smspiegel checkout 173ef45c9716f0363ee073401abb1077675e9057
cd ..
```

Rockbox は完全なクローンにしておくと、報告で挙げたコミット（`sources.tsv` の S04–S13）をそのまま確かめられる（korakuen の `40_src/rockbox` は浅いクローン）。RepriseOS は履歴ごと取得する（`onb_sarif_scan.py` が `git show 90fec6f0…:<パス>` で 2.0.1／2.0.4 の解析データを読む）。smspiegel のブランチ `qemu/repriseos-2.0.4`（`4d916d78`）と `qemu/repriseos-2.0.5`（`a940acc0`）は、普通のクローンに `origin/` として入る。

### 4.3 QEMU のビルド

```bash
git clone https://github.com/davidmonterocrespo24/qemu-ipod-classic.git 60_emulation/qemu-src
git -C 60_emulation/qemu-src checkout 1c33be87c7e97b56053142ae9d7f0686feaed504
git -C 60_emulation/qemu-src apply ../patches/qemu-drive-profile.patch   # 変更は hw/arm/ipod_classic/ipod_classic_ata.c だけ（+834/−4）
mkdir -p 60_emulation/qemu-build && cd 60_emulation/qemu-build
../qemu-src/configure --cc=/usr/bin/clang --cxx=/usr/bin/clang++ --python=/usr/bin/python3 \
  --enable-sdl --disable-cocoa --target-list=arm-softmmu --disable-capstone --disable-slirp \
  --extra-cflags=-I/usr/include/openssl --extra-ldflags=-lcrypto --disable-werror --enable-pie
ninja -j20 qemu-system-arm
cd ../..
sha256sum 60_emulation/qemu-build/qemu-system-arm   # korakuen では 022cda93…（環境が違えば値は変わる）
```

- `patches/qemu-drive-profile.patch`（SHA-256 `a6f58d87…`）が最終版。きれいなクローンに `git apply` でき、ビルドに使ったソースと同一になることを 2026-12-22 に確かめた。
- `patches/` の Python スクリプトと `drive_profile_block.c` は、改変を段階的に加えるのに使った道具（`apply_drive_profile.py` → `add_fault_injection.py` → `add_media_ready.py` → `add_busy_status.py`）。再現にはパッチだけを使えばよい。
- 追加した機能はすべて環境変数で有効にする（`IPOD_IDENTIFY`、`IPOD_SMART`、`IPOD_ATA_STRICT`、`IPOD_ATA_NO_LBA48`、`IPOD_ATA_BUSY_MS`、`IPOD_ATA_MEDIA_READY_MS`、`IPOD_ATA_BUSY_STATUS`、`IPOD_ATA_FAIL_RW_EVERY`／`_FIRST`、`IPOD_ATA_LOG`。説明は REPORT §4.1）。変数を与えなければ元の動作のままなので、最終版のビルドで全ケースを再現できる（§6）。

### 4.4 ディスクイメージの作成

```bash
bash 60_emulation/build_images.sh
```

- `images/iflash-layout.img`（3,897,344 × 512 B）と `images/hitachi-layout.img`（78,140,160 × 512 B、スパースファイル）を作る。どちらも、ブロック0＝実物の MBR（iFlash／日立の再構築後）、4K ブロック63＝iFlash の 192 MiB ファームウェア領域、データ領域＝`mkfs.fat` で作った FAT32（4096 B セクター）にユーザーの `.rockbox` をコピーしたもの。
- `images/rockbox.bin` は、ユーザーの `rockbox.ipod` から8バイトのヘッダー（チェックサム＋`ip6g`、`rockbox.ipod.header.txt`）を除いたもの。SHA-256 `44ef97e3901736f026ea0bc6e3e6260ac77d735a44d64d11212d0cf37a754658`。
- `images/SHA256SUMS` には、イメージの先頭 256 MiB の SHA-256 も記録した（iFlash `4c473cde…`、日立 `894752bd…`）。ただし `mcopy` がコピーした時刻を FAT のディレクトリ項目に書くので、作り直すとこの2つの値は一致しない（`rockbox.bin` は一致する）。結果には影響しない。

### 4.5 エミュレーションの実行と集計

```bash
bash 60_emulation/run_matrix.sh    # 00, A1–A3, B1, C1, D1, E1–E5, F1, G1（14ケース：基準と、日立の条件を1つずつ変えたもの）
bash 60_emulation/run_faults.sh    # D1r, H1–H4（読み書きエラーの注入）
bash 60_emulation/run_spinup2.sh   # D1r2, I1–I4（モデル2：最初のメディアアクセスまでの遅れ）
bash 60_emulation/run_status3.sh   # D1r3, J1–J4（モデル3：BSY の間の状態レジスタの値 0xFF／0x81）
python3 60_emulation/summarize_runs.py   # → 60_emulation/runs/RESULTS.md, RESULTS.tsv
```

- 1ケースだけ動かすとき：`DUR=34 SHOTS="4 8 12 16 20 26 32" bash 60_emulation/run_case.sh <ケース名> <イメージ> [VAR=値 …]`。例：`bash 60_emulation/run_case.sh X1_test $PWD/60_emulation/images/hitachi-layout.img IPOD_IDENTIFY=$PWD/10_hitachi/ata/identify_info.bin IPOD_ATA_STRICT=1 IPOD_ATA_BUSY_MS=3000 IPOD_ATA_BUSY_STATUS=0xff`（結果は `runs/X1_test/` に残り、`summarize_runs.py` の集計にも入るので、不要になったら消す）
- 出力は `60_emulation/runs/<ケース>/`：`env.txt`（日時・QEMU と rockbox.bin のハッシュ・環境変数）、`ata.log`（コマンド・レジスタ・応答・仮想時刻）、`shot-XXs.png`（画面）、`summary.txt`、`monitor.log`、`qemu.stderr`。
- 各スクリプトはケースを並列に動かし、1回あたり約40秒で終わる。被試験OSは純正OSではなくユーザーの Rockbox 4.0（理由は REPORT §4.2）。
- 画面写真は実時間で撮るので、ステータスバーの時計の部分だけが実行ごとに変わる（`summarize_runs.py` はその違いを同じ「メインメニュー」として扱う）。ATA ログの時刻も実行ごとに数 ms ずれる。

### 4.6 RepriseOS の確認（`40_src/repriseos` が必要）

```bash
# RepriseOS のストレージ判定（payload/rvx/storage.c、無改変）を実データで動かす → out/reprise_storage_check.txt
cc -O0 -I40_src/repriseos/payload -o /tmp/reprise_storage_check \
   50_analysis/reprise_storage_check.c 40_src/repriseos/payload/rvx/storage.c
/tmp/reprise_storage_check 10_hitachi/ata/identify_info.bin 20_iflash/ata/identify_info.bin

# 修正パッチの試験（40_src は変更せず、一時ディレクトリで適用。RepriseOS 自身のテストに日立のケースを追加）
bash 50_analysis/run_reprise_storage_fix_test.sh   # → 50_analysis/out/reprise_storage_fix_test.txt

# インストーラーの補助プログラムのディスク検査（usb-helper/layout.c の file_layout_ok、無改変）
bash 50_analysis/run_reprise_layout_check.sh       # → 50_analysis/out/reprise_layout_check.txt
```

`run_reprise_layout_check.sh` は、エミュレーション用イメージ2つと、再構築前の日立の配置を `/tmp` に一時的に組み立てたスパースイメージ（終了時に削除）を検査する。実機の今のデータ領域のブートセクターは取得していないので、日立の今の状態についての結果は近似である（REPORT §12.2.3、T4）。

### 4.7 報告書と一覧の再生成

```bash
python3 90_report/make_sources_tsv.py   # → 90_report/sources.tsv
python3 90_report/build_report.py       # → REPORT.md（原稿 part1–3 ＋ 付録A–H を生成した出力から組み立てる）
bash 90_report/make_manifest.sh         # → MANIFEST.sha256（範囲は §7）
bash 90_report/make_dist_tar.sh         # → dist/ipod7g-hitachi-investigation-report-20261222.tar.gz と .sha256
```

### 4.8 ハッシュの確認

```bash
sha256sum -c MANIFEST.sha256                    # korakuen の $ROOT で
sha256sum -c --ignore-missing MANIFEST.sha256   # 配布用 tar を展開した場所で（tar にないファイルは飛ばす）
```

### 4.9 フォーク版エミュレーターでの再試験（第2版。REPORT §9.6、付録F）

```bash
git clone https://github.com/smspiegel/qemu-ipod-classic.git 60_emulation/forks/smspiegel-src
git -C 60_emulation/forks/smspiegel-src checkout 173ef45c9716f0363ee073401abb1077675e9057
git -C 60_emulation/forks/smspiegel-src apply ../patches/qemu-drive-profile-fork.patch   # 変更は hw/arm/ipod_classic/ipod_classic_ata.c だけ（+939/−5）
mkdir -p 60_emulation/forks/smspiegel-build && cd 60_emulation/forks/smspiegel-build
../smspiegel-src/configure --cc=/usr/bin/clang --cxx=/usr/bin/clang++ --python=/usr/bin/python3 \
  --enable-sdl --disable-cocoa --target-list=arm-softmmu --disable-capstone --disable-slirp \
  --extra-cflags=-I/usr/include/openssl --extra-ldflags=-lcrypto --disable-werror --enable-pie
ninja -j20 qemu-system-arm
cd ../../..
sha256sum 60_emulation/forks/smspiegel-build/qemu-system-arm   # korakuen では 55c673d1…（環境が違えば値は変わる）

bash 60_emulation/forks/run_matrix_fork.sh        # OS=rockbox（既定）：元の29ケース＋K1–K8 の37ケース。JOBS=10 で約7分
python3 60_emulation/forks/summarize_fork.py      # → 60_emulation/forks/RESULTS-fork.md, RESULTS-fork.tsv
```

- `patches/qemu-drive-profile-fork.patch`（SHA-256 `5c01bfbe…`）は、§4.3 のパッチのドライブプロファイルの部分をフォークに移植し、`patches/add_irq_model.py` で ATA の割り込みのモデルを加えたもの。ビルドに使ったソースの差分（`git diff`）と同一である。
- 環境変数は §4.3 と同じものに、割り込みの `IPOD_ATA_IRQ_BITS`、`IPOD_ATA_DEVIRQ_NONDATA`、`IPOD_ATA_DEVIRQ_DELAY_MS` が加わる（K1–K8。すべて【仮定】の条件）。与えなければフォークの元の動作になる。
- ディスクイメージは §4.4 の2つを使う（`IMG_IF`／`IMG_HI` で変更できる）。各ケースは独立した QEMU で、`-snapshot` なのでイメージは変更されない。一部だけ動かすときは `ONLY=<正規表現>`、コアが少なければ `JOBS` を減らす。出力は `60_emulation/forks/runs-<OS>/<ケース>/`（中身は §4.5 と同じ）。
- Apple 系は `OS=stock204|stock205|reprise204|reprise205 bash 60_emulation/forks/run_matrix_fork.sh` で動く。入力（`60_emulation/forks/inputs/<OS>/`。復号した osos と SysInfo）の作り方は `60_emulation/forks/INPUTS.md`。本調査では入力がなく、すべて SKIPPED になった。入力は MANIFEST にも tar にも入れない。

### 4.10 ファームウェア領域と IPSW の照合（第2版。REPORT §7.3、付録G）

```bash
mkdir -p 30_reference/ipsw && cd 30_reference/ipsw
curl -sSL -o iPod_35.2.0.4.ipsw https://archive.org/download/iPod_35.2.0.4/iPod_35.2.0.4.ipsw
curl -sSL -o iPod_38.2.0.5.ipsw https://archive.org/download/ipod_38.2.0.5_202407/iPod_38.2.0.5.ipsw
sha256sum *.ipsw                                   # §5 の値と比べる
unzip -o iPod_35.2.0.4.ipsw -d extracted && unzip -o iPod_38.2.0.5.ipsw -d extracted   # IPSW は zip
cd ../..
python3 50_analysis/ipsw_compare.py 20_iflash/disk/firmware-192MiB.img \
    30_reference/ipsw/extracted/Firmware-35.9.0.4 30_reference/ipsw/extracted/Firmware-38.9.0.5 \
    > 50_analysis/out/ipsw_compare.txt
```

- IMG1 の項目は「0x800（ヘッダー）＋DataLength」で比べる。索引の長さ（DataLength−0x800）で切ると、本体の終わり・署名・証明書が漏れる（スクリプトの冒頭の説明）。
- `60_emulation/forks/extract_fw_entry.py` は、同じ切り出し方でファームウェア領域から osos などを（復号せずに）取り出す（`INPUTS.md` の0）。

### 4.11 ONB の Ghidra 解析データの比較（第2版。REPORT §12.4 の3、付録H）

```bash
python3 50_analysis/onb_sarif_scan.py 40_src/repriseos > 50_analysis/out/onb_sarif_scan.txt
```

RepriseOS のリポジトリにある SARIF 形式の解析結果（`ghidra/analysis/<版>/NOR/modules/`。命令のバイト列は含まない）だけを、`git show` で読む。2.0.1／2.0.4 は `90fec6f0`、2.0.5 は `141d73af` の版。Apple のバイナリは要らない。

## 5. 主なハッシュ（SHA-256）

| 対象 | SHA-256 |
|---|---|
| 転送用 tar `00_transfer/iPod-Hitach-transfer.tar` | `f8cc35d2e03bc11eb9b616089663cc45a367d9d43a997177536e79c596dbb59e` |
| QEMU 改変パッチ（最終版）`60_emulation/patches/qemu-drive-profile.patch` | `a6f58d8748a8dede04ace9da9f715c8992241561b6ce2e8a77231404e7e07386` |
| 同（モデル3を加える前の版）`patches/history/qemu-drive-profile.d93e4b0d.before-model3.patch` | `d93e4b0d3eb1340112e3443b689a049f401920d4d795368433f88f38cd25ee08` |
| 最終版の QEMU（korakuen でビルド）`qemu-build/qemu-system-arm` | `022cda9372fa5be450d0219fad8f1583b61b092361ba335b16b77dc6e49dec8b` |
| 被試験OS `60_emulation/images/rockbox.bin` | `44ef97e3901736f026ea0bc6e3e6260ac77d735a44d64d11212d0cf37a754658` |
| iFlash 配置のイメージ（先頭 256 MiB） | `4c473cde4df76bc6e2b101f336f69dae0d075c1ea28a844b32cc5253ab45026f` |
| 日立配置のイメージ（先頭 256 MiB） | `894752bd7302dbbb1cc98c8a08b2c18526e9fab5a6a27f16f4e64ea6bd72b20b` |
| RepriseOS 修正パッチ `50_analysis/reprise_storage_fix.patch` | `3ce0d2ba8d7db916137d4e37790d595499fc33db7f58bafb13ff11a9090bcdcc` |
| `50_analysis/run_reprise_storage_fix_test.sh` | `d2dec5f493217e0297a469d13255e66c08633155fdb970bfb38074648e0194ec` |
| `50_analysis/reprise_layout_check.c` | `1d7c281fb300a97890227b6b2d766213f2029a0a299e712c8a4e7a9e30a9a506` |
| `50_analysis/run_reprise_layout_check.sh` | `07215c312028a75bb5c3458178ccc287440a8051bfa492d24373d29edd768390` |
| フォーク版への移植パッチ `60_emulation/forks/patches/qemu-drive-profile-fork.patch` | `5c01bfbe2fcd32073d6243f6b81ce5ba3fdaefaa3c5deccde62a4bb3637b1774` |
| 割り込みのモデルを加えるスクリプト `60_emulation/forks/patches/add_irq_model.py` | `5897df0d779afebca955a6fc20530b08d1c393e5ae3b185884d6a911c338bbd7` |
| フォーク版の QEMU（korakuen でビルド）`forks/smspiegel-build/qemu-system-arm` | `55c673d1046928fc55df9f2e21bb08c855f35736de7004b55b24caeaf35b82f2` |
| Apple `iPod_35.2.0.4.ipsw`（archive.org） | `7ef835c74b08f0bda3566001496cb764afbe0600cb1afec1145c259bc34ad7d0` |
| 同じ IPSW の `Firmware-35.9.0.4` | `0b36bdb4b93685a4cb24153201a96f44124d9f50eb7c6239e203d3e917405942` |
| Apple `iPod_38.2.0.5.ipsw`（archive.org） | `80f974edea54ae4c9b659578a0c4d74438ffd94b8270944ec0cfc8f10e90eb2d` |
| 同じ IPSW の `Firmware-38.9.0.5` | `9450c5b51f8785d41c1eef041eac3c7a521d0b325d730f591759b49d041086aa` |

その他のファイル（`REPORT.md` を含む）は `MANIFEST.sha256` を参照。

取得したリポジトリ：qemu-ipod-classic `1c33be87`（2026-09-04）、qemu-ipod-nano `782d75f1`（2024-04-03）、Rockbox `02b41722`（2026-12-21。v4.0 はタグ `v4.0-final`＝`e094c599f`、RepriseOS が固定している版は `10ec9bd53`）、RepriseOS `141d73af`（2026-12-15）、RepriseOS installer `9bffe891`（2026-12-20）、wInd3x `3c0f2a6f`（2026-11-19）、giek2000 ipod-classic-firmware-research `2b916dc4`（2026-08-08）、mica-angeli/qemu-ipod-classic `8eedfb97`（2026-10-11）、smspiegel/qemu-ipod-classic `173ef45c`（2026-12-04。ブランチ `qemu/repriseos-2.0.4` は `4d916d78`、`qemu/repriseos-2.0.5` は `a940acc0`）。ONB の 2.0.1／2.0.4 の解析データは RepriseOS `90fec6f0`（2026-10-09）から読んだ。完全なハッシュと Web 資料は `90_report/sources.tsv`。

## 6. ケースごとに使った QEMU

パッチは段階的に機能を足したので、ケースによって QEMU のビルドが違う（各 `runs/<ケース>/env.txt` に記録）。ビルドし直すたびに、D1 と同じ条件の対照ケース（D1r・D1r2・D1r3）を流した。コマンドの種類と回数、最後の画面は D1 と同じだった（違いは実時間で撮った時計の表示と、数 ms の時刻のずれだけ）。

| QEMU（SHA-256 の先頭16桁） | ケース | その時点の機能 |
|---|---|---|
| `df3d660edec62f3a` | 00, A1–A3, B1, C1, D1, E1–E5, F1, G1（14） | 実ドライブの IDENTIFY・SMART、STRICT、NO_LBA48、BUSY_MS（モデル1）、ログ |
| `1cdcef7e026a874f` | D1r, H1–H4（5） | ＋読み書きエラーの注入 |
| `72bf3d68c8dbbcbb` | D1r2, I1–I4（5） | ＋モデル2（MEDIA_READY_MS）。パッチは `history/` の `d93e4b0d…` |
| `022cda9372fa5be4` | D1r3, J1–J4（5） | ＋モデル3（BUSY_STATUS）。パッチは最終版 `a6f58d87…` |

フォーク版（§4.9）は、37ケースすべてを一つのビルド（`55c673d1046928fc`、パッチ `5c01bfbe…`）で実行した。

## 7. `MANIFEST.sha256` の範囲

- 含む：`REPORT.md`、`00_transfer/`（tar 本体を含む）、`10_hitachi/`、`20_iflash/`、`30_reference/`、`50_analysis/`、`60_emulation/` のスクリプト・パッチ・ログ・`runs/`・`images/` の小さなファイル（`rockbox.bin`、`SHA256SUMS`、`*.txt`、`*.log`）、`60_emulation/forks/`（下の除外分を除く）、`90_report/`。`30_reference/ipsw/`（IPSW と展開したファイル）は MANIFEST には入れるが、tar には含めない。
- 含まない：`README.md` と `MANIFEST.sha256` 自身、`dist/`、`01_original/`（`00_transfer/korakuen-received-sha256.txt` に953件の SHA-256 がある）、`40_src/`・`60_emulation/qemu-src/`・`qemu-build/`（§5 のコミットとパッチから再現できる）、`60_emulation/images/*.img`（40 GB のスパースファイル。先頭 256 MiB の値は `images/SHA256SUMS`）、`images/stage/`、`60_emulation/forks/smspiegel-src/`・`smspiegel-build/`（§5 のコミットとパッチから再現できる）、`60_emulation/forks/inputs/`、`__pycache__/`。
- 作成は `bash 90_report/make_manifest.sh`。原稿（`90_report/REPORT_part*.md`）を直したときは、`build_report.py` を実行してから作り直す。

## 8. 置き場所

- korakuen：`/home/denken/ipod7g-hitachi-investigation/`（すべて。配布用 tar は `dist/`）
- Seafile：`(private Seafile archive: ipod7g-hitachi-investigation-20261222/)` に `REPORT.md`、`README.md`、配布用の `ipod7g-hitachi-investigation-report-20261222.tar.gz` とその `.sha256` を置いた（第2版で同じ名前のまま上書き）。

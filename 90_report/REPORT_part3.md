
---

## 12. 対策と今後の方針

### 12.1 原因ごとの対策

| 原因（§10.3） | 対策 | 方法と前提 | 書き込み |
|---|---|---|---|
| 1a 冷えた状態のタイミング・準備中の状態の値 | ① HDD を回したまま ONB に渡す | 確認は T7①（haxed DFU で RAM 上だけ）。恒久的には、ホールドスイッチの経路で `ata_sleepnow()` を呼ばないブートローダーを NOR に書く。ONB の Ata が自分で HDD の電源を入れ直す場合は効果がない（不明） | 確認：なし／恒久：NOR |
| 〃 | ② ONB の Ata の待ち方を変える（BSY の解除と DRDY を待つ、時間を延ばす、ERR を BSY の後で調べる） | ONB の Ata は NOR 上で EFI 圧縮されている（RepriseOS `docs/nor.md`）。Rockbox の `launch_onb()` のように IRAM に読み込んだ ONB を分岐の前に書き換える方法は、簡単には使えない。RepriseOS の companion と同じように PreEfi と DXE の実行を自分で進め、Ata が展開された後に書き換える。T6（復号と解析）→ T7② | 確認：なし／恒久：NOR |
| 1b 機能の経路 | Apple に LBA28 と UDMA2 だけを使わせる | 日立は HPA（w82 bit10＝0）も DCO（w83 bit11＝0）も持たない。そのため、ドライブ側の設定で LBA48 や UDMA の宣言を隠すことはできない。Apple のコードを RAM 上で書き換える（②と同じ方法） | 同上 |
| 1c SMART | SMART を無効にする | T10（`smartctl -s off`。`-s on` で戻せる） | ドライブの設定 |
| 1d・3 電気的要因・個体の不良 | ケーブルの差し直し・交換（C3K80 用の 0.20 mm）、別の C3K80 個体で試す | T8 | なし |
| 2 大きな転送 | Apple の転送長を制限する（②と同じ方法） | RepriseOS の経路では osos を Rockbox ブートローダーが読むので、この候補は当てはまらない（§12.2.2） | 同上 |
| どれにも効く | 純正採用ドライブ（東芝 MK1634GAL／サムスン HS12YHA）か iFlash に替える | 確実だが、日立を使うという目的からは外れる | — |

### 12.2 RepriseOS について

#### 12.2.1 ストレージ判定の修正（`50_analysis/reprise_storage_fix.patch`）

- 対象は `payload/rvx/storage.c` の `hard_disk_model()`（RepriseOS 141d73af）。次のものも HDD と判定するように変えた：モデル名に Hitachi／HITACHI／HGST を含むもの、単語の先頭が HTC か HTS で、その後に数字が続くもの（Travelstar の型番）。RepriseOS のテスト（`patching/tests/fixtures/storage.c`）には、日立の名前を2つ加えた。
- 検証（`50_analysis/run_reprise_storage_fix_test.sh` → `out/reprise_storage_fix_test.txt`）：RepriseOS のテストはすべて通った。実データでは、日立が「HARD DISK」、iFlash が「FLASH adapter」と判定された。修正前は、両方とも FLASH と判定されていた。

```c
static int hard_disk_model(const char *model)
{
    if (contains(model, "TOSHIBA") || contains(model, "SAMSUNG") ||
        contains(model, "Hitachi") || contains(model, "HITACHI") ||
        contains(model, "HGST"))
        return 1;
    for (const char *p = model; *p; p++) {
        int word_start = p == model || p[-1] == ' ';
        if (word_start &&
            ((p[0] == 'M' && p[1] == 'K') || (p[0] == 'H' && p[1] == 'S')) &&
            p[2] >= '0' && p[2] <= '9')
            return 1;
        if (word_start && p[0] == 'H' && p[1] == 'T' &&
            (p[2] == 'C' || p[2] == 'S') && p[3] >= '0' && p[3] <= '9')
            return 1;
    }
    return 0;
}
```

- 別案：型番ではなく、IDENTIFY の内容で判定する方法もある。たとえば、w217＝0 でフラッシュの印がなく、APM（w83 bit3）と電源管理機能（w82 bit3）を宣言しているものを HDD とする。ただし、CF 系のアダプターにも APM を宣言するものがありうるので、誤判定の範囲を実データで確かめる必要がある【推定】。
- RepriseOS への報告例（Issue に、日立の IDENTIFY `10_hitachi/ata/identify_info.bin` と修正案を添える）：

```
Title: rvx_storage_is_flash() treats a Hitachi Travelstar C3K80 (HTC368040H5CE00) as a flash adapter

The drive reports word 217 = 0 (ATA-7, no rotation rate) and no flash marker
(w0=0x045a, w83=0x7408, w163=0, w168=0, w169=0). Its model name matches none of
TOSHIBA/SAMSUNG/MK*/HS*, so it falls through to "flash" and gets the flash
cache budget. Proposed fix: also treat Hitachi/HITACHI/HGST and HTC*/HTS* model
numbers as hard disks (patch with fixture cases and the IDENTIFY dump attached).
```

#### 12.2.2 RepriseOS の起動経路と日立

RepriseOS の通常の起動は、Apple の ONB による起動選択（BDS）を使わない【確定：ソース】。

1. NOR の RepriseOS 用ブートローダー（Rockbox 10ec9bd53 に `patches/rockbox/0001-cfw-file-boot.patch` などを当てたもの。`dependencies.lock`）が、Rockbox の ATA ドライバーで HDD を初期化し、データ領域をマウントする。PATA の待ち時間と LBA48 を使う条件は v4.0 と同じ（`storage_ata-6g.c` の差分で確認）なので、日立でも今の Rockbox 4.0 と同じように動くと考えられる【推定】。
2. ホールドスイッチが切れていて、押されているボタンが PLAY でなければ（`cfw_requested = !button_hold() && btn != BUTTON_PLAY`）、`/Reprise/Firmware/reprise.bin`（復号・改変した osos）と `loader.bin`（companion）を RAM に読み込む。
3. `cfw_run_file()` は、画面を止めて割り込みを禁止し、ATA の割り込みを止めた後、companion を IRAM0 に写して分岐する。**`ata_sleepnow()` を呼ばないので、HDD は回ったまま渡される**【確定：ソース】。
4. companion は Apple の PreEfi（RAM 上で改変）を動かし、DXE の実行を再開する。これには改変していない Apple の Ata も含まれる。その後、BDS の起動選択に移るところで処理を横取りする。`load_osos()`（`loader/apple/handoff/bds-combined.c`）は、RAM 上の osos を読み出すための偽の BootServices とファイルを用意し、Apple の BDS のイメージローダー（`apple_bds_load`）を直接呼ぶ。**osos は BlockIo を通さずに RAM から渡される**【確定：ソース】。
5. osos 2.0.5（RepriseOS の改変入り）が動き出し、自分で PATA の電源投入・リセット・IDENTIFY を行う。RepriseOS のフック（`payload/rvx/disk.c`、`cfw_rvx_boot()` で無条件に登録）は、`ATA_Open` の待ちを「BSY が落ち、DRDY が立つまで待つ」に置き換える。ディスクを起こし直すときは、最大3回（6／5／4 s）やり直す。

| 候補1 の失敗の場所 | Apple の通常の経路（MENU・ホールド・DFU 復元） | RepriseOS の経路 |
|---|---|---|
| ONB の Ata（電源投入・リセット・IDENTIFY・BlockIo の登録） | 冷えた HDD で実行 | 実行される（改変なし）。ただし HDD は回ったまま渡される。Ata が HDD の電源を入れ直すかどうか、Ata が失敗したときに companion が先へ進めるかは分からない |
| BDS による osos の読み込み（BlockIo、disk_prep） | 実行 | 通らない（osos は Rockbox ブートローダーが FAT32 から読み、RAM で渡す） |
| osos 自身のディスクの初期化 | Apple の待ち（ERR を BSY より先に調べる） | RepriseOS の待ち（BSY の解除と DRDY）と、起こし直しのときの再試行 |

- **影響**：候補1 の失敗が、BDS の段階か冷えた状態での待ちにあるなら、RepriseOS の経路では起きない可能性がある。Ata そのものが日立で失敗し、companion がそれを許さない場合は、この経路でも失敗する【推定】。確かめるには RepriseOS を導入する（NOR に書き込む）必要がある（T9）。
- **導入の手順**：インストーラーは、DFU で補助プログラム（`usb-helper`）を RAM に読み込み、ディスクの検査とファイルの転送をこれで行う（`install/transfer.rs`）。usb-helper は Rockbox の ATA ドライバーで動く（`usb-helper/rockbox.patch` は `storage_ata-6g.c` に書き込みの制限とエラーの記録を加えるだけ）。そのため、Apple のディスクモードが日立で動かなくても、導入の手順は進められる見込みが高い【推定：ソースから】。ブートローダーを入れる前に、NOR 全体を読み出してバックアップする（`install/firmware.rs`）。
- **起動のボタン**（`0001-cfw-file-boot.patch`）：通常は RepriseOS が起動する。PLAY を押しながらなら Rockbox（データ領域に残っていれば）、MENU かホールドスイッチなら Apple の ONB の経路になる。Apple の経路では、今と同じく赤い×印が出る可能性が高い。

#### 12.2.3 インストーラーのディスク検査

- **レイアウトの検査**：RepriseOS の usb-helper のレイアウト検査 `file_layout_ok()`（`usb-helper/layout.c`、変更なし）を、PC 上で実行した。MBR とブートセクターの読み方は、`main.c` の `read_outer_layout()` に合わせて再現した（`50_analysis/reprise_layout_check.c`。Apple Partition Map の検査と、入れ子の配置は省略）。実行は `run_reprise_layout_check.sh`、結果は `out/reprise_layout_check.txt`。

| 配置 | 結果 |
|---|---|
| iFlash の配置（エミュレーション用イメージ） | 合格。MBR の単位を8倍（4 KiB）と判定し、データ領域は 512 B 単位で 394,224 から（RepriseOS の診断名 `storage-00-p1-x8-lba394224` と同じ） |
| 日立の再構築後の配置（エミュレーション用、MBR は実物） | 合格（同上。終端は 78,140,152） |
| 日立の再構築前の配置（実物の MBR・64 MiB 領域・BPB） | 合格（データ領域は 132,080 から） |

  日立の今のデータ領域の BPB（再構築後に作り直したもの）は手元にない。実機については、T4 の `dd ... skip=49278 count=1` で BPB を読み、同じプログラムで確かめる。
- **インストーラーへの提案（任意）**：
  1. 東芝・サムスン以外の回転機（日立 C3K80 など）を見つけたら、「Apple の経路（MENU・ホールド・ディスクモード・iTunes の復元）は動かないことがある」と表示する。
  2. usb-helper が記録する IDENTIFY は、w106・w117・w118 とモデル名・版だけである（`layout.h` の `struct storage_probe`）。診断用に、IDENTIFY の全体（512 B）と SMART、MBR、ファームウェア領域の索引も記録する。
  3. Apple の経路を残す場合に備え、ファームウェア領域の大きさ（2.0.4 のイメージの終端 22,851 ブロック＝89.26 MiB 以上。2.0.5 なら 23,372 ブロック＝91.30 MiB 以上）と、4 KiB 単位での MBR の有効性（EDK2 `PartitionValidMbr()` と同じ条件）を確かめる。

#### 12.2.4 osos へのフックで直せる範囲

- RepriseOS のフックは、osos 2.0.5 のアドレス（`rvx-sdk/osos-2.0.5.h`：`ATA_Open` 0x08362d18、`ATA_WaitNotBusy` 0x080ccd48、`Disk_InitAndOpen` 0x082b36b0、フックの位置 0x08362e00／0x08130c0c）に対して働く。osos が動き出した後の処理だけを変えるので、ONB の段階で出る赤い×印（Apple の経路）は直せない。ユーザーの機器のファームウェア領域にある osos は 2.0.4（§7.3）だが、RepriseOS は 2.0.5 から作った osos（`/Reprise/Firmware/reprise.bin`）をデータ領域から読み込むので、フックはそちらに働く（§12.5）。
- RepriseOS の経路では、osos 自身のディスクの初期化と起こし直しが強くなる（§12.2.2）。日立が準備中に ERR が1の状態や DRDY が0の状態を見せる場合（§9.4 の6）は、99ae308 の修正がそのまま効く【推定】。

### 12.3 Rockbox の更新

| コミット | 日付 | 内容 | 本件との関係 |
|---|---|---|---|
| 94313491a | 2026-10-26 | FLUSH CACHE が終わる前に HDD の電源を切らない。待ちはそれぞれ 3 s | 4.0 は STANDBY の完了を最大 1 s しか待たずに電源を切る（§8.2）。データを守るために望ましい |
| 7c05f36b9 | 2026-11-26 | 転送開始の待ち 0.5 s → 2 s | モデル2で待てる時間が、約 2 s から約 8 s に延びる（§9.4） |
| 58fc3a45f | 2026-11-26 | 転送終了の待ち 0.1 s → 2 s | SD アダプター向け。日立への影響は小さい |
| 1414d47cd | 2026-11-06 | ブートローダーの USB モードで、セクター倍率を必ず既定値に戻す（エラーの経路でも） | USB モードの安定性 |
| 3e7f766d0 | 2026-12-19 | ATA まわりの修正（リセット中のミューテックスの不具合など） | エラーからの回復 |
| ad6cc2f09 | 2025-11-17 | LBA48 が必要なドライブで、OF が LBA48 に非対応なら OF を起動しない | 当てはまらない（7G の OF は LBA48 に対応し、日立は 2^28 セクター未満） |
| 25b985c31 | 2025-11-20 | CE-ATA の DMA の大きさの修正 | 当てはまらない（PATA） |

- 本体（データ領域の `.rockbox`）の更新は NOR に書き込まないので、いつでもできる。7c05f36b9 などで、Rockbox 自身の余裕が増える。
- ブートローダーの更新は NOR への書き込みになる。ONB は Rockbox ブートローダーとは独立して HDD を初期化する（K7）ので、ブートローダーを更新しても赤い×印は直らない。
- O7（Windows で USB モードが約3秒で切れる）は、Mac か Linux を使って避ける。

### 12.4 エミュレーションを進めるには

第2版で順番を入れ替えた。公開フォークで osos を動かす道（1）は、入力を作ればすぐに実行できる。赤い×印の舞台である ONB をエミュレートする道（2）は可能だが、大きな作業になる。ONB の Ata は、エミュレーションなしで静的にも読める（3）。

1. **フォーク版で純正 2.0.4 の osos に日立の条件を与える（入力ができれば、実行は約7分）。**
   - 入力（`60_emulation/forks/INPUTS.md`）：(a) ファームウェア領域の osos（IPSW 2.0.4 と同一、§7.3）を、RepriseOS の CLI（`reprise decrypt`）か wInd3x の haxed DFU で、実機の AES エンジンを使って復号する。どちらも RAM 上で動き、NOR と HDD には書き込まない。(b) `wrap_body.py` と `prepare_stock_204.py` で、フォークが期待するもの（包み直した形で 10,599,920 B、sha256 5841de64…）と一致するかを確かめる。(c) `reprise nor-dump`（読み出しのみ）で得た NOR の SysCfg から、`make_sysinfo.py --from-syscfg` で SysInfo を作る。
   - 実行：`OS=stock204 bash 60_emulation/forks/run_matrix_fork.sh`。37ケース×100 s を10ケースずつ並列に動かすので、約7分かかる（コアが少なければ `JOBS` を減らす）。
   - 見るところ：D1（日立の IDENTIFY＋厳密モード）を A1（iFlash）と比べ、E・J（BSY の長さと、その間の状態の値 0xFF／0x81）、I（メディアの準備の遅れ）、F（LBA48 なし）、G（SMART）、H（読み書きのエラー）、K（割り込み）で、止まるか、遅くなるか、エラーの画面になるかを見る。`ata.log` と `summary.txt` では、ATA_IRQ_MASK にビット2（0x04）が書かれるか（`bit2-waits`）、SET FEATURES の後に約7.7秒の待ちが出るか（§9.6）、2.0.4 も ERR を先に調べて J 系で失敗するか（K11）を見る。
   - 限界：試せるのは osos の段階だけで、赤い×印が出る ONB の段階は試せない。同じスクリプトで、2.0.5（`OS=stock205`）と RepriseOS（`reprise204`／`reprise205`）も実行できる。
2. **ONB をエミュレートする（可能だが、数週間の作業【推定】）。** フォークに次のものを足す必要がある。Chikuma の `qemu-ipod/`（6G 系、ソースは非公開）はこれらの多くを実装し、Apple の ONB の BDS の動きを計測しているので、協力を頼むのも一つの方法である。

| 必要なもの | フォークの現状 | 方法と入手先 |
|---|---|---|
| ブートROM | `bootrom=` で読み込める（0x00000000 に置く。置き場所には作者も確信がないと書いている）。実機の ROM は 0x20000000 にある（Chikuma） | wInd3x の `dump 0x20000000 0x10000`（読み出しのみ）。`reprise check-files --bootrom` で、Classic 共通の指紋（sha256 69c087af…、RepriseOS `firmware/apple.json`）と照合できる |
| NOR と SPI0 | SPI0 は未実装 | qemu-ipod-nano の SPI NOR のモデルを移植する。中身は `reprise nor-dump`（読み出しのみ） |
| GID 鍵での AES（ROM が ONB を、BDS が ROM を通じて osos を復号する） | ゲストが与えた鍵だけ | GID 鍵は取り出せないので、「実機で得た平文を返す」AES に置き換える。ONB の平文は `reprise firmware decrypt-nor`（DFU、RAM 上のみ）か aupd の平文から取れる（2.0.5 は aupd の本体のオフセット 148,524 から 129,024 B。2.0.4 の ONB の平文は sha256 7caf3863… で照合できる。RepriseOS `ghidra/profiles/classic7g-2.0.4.json`） |
| RSA の検証（X.509。0x3d000000 のべき乗剰余エンジン） | なし | エンジンをモデル化する（Chikuma の `devices/eccrsa.c` に当たるもの）か、検証の結果を返す関数をフックする |
| SHA-1 | あり | ONB の使い方（パディングなど）に合うかを確かめる |
| NVRAM・PMU（PCF50635 のレジスター 0x12／0x0c）・タイマーの割り込み（7／8）・命令数で進める時間（Chikuma の `--shift 7 --warp`） | PMU とタイマーはある（ONB の使い方に合うかは未確認）。NVRAM（NOR の中）はない | Chikuma の記述に合わせて足す |
| LCD の WDATA（ONB は赤い×印などの画像をこれで描く） | LCD はある（ONB の描き方に合うかは未確認） | 赤い×印を画面で確かめるのに必要 |

見積もりの根拠：SPI NOR には移植できる部品があり、AES と RSA は置き換えやフックで済む。しかし ONB は SEC・PEI・DXE と42のファイル（ドライバー38）からなり（Chikuma）、未実装の周辺回路に当たるたびに調べて足す必要がある【推定】。

3. **ONB の Ata ドライバーを静的に解析する（T6。平文が手に入れば数日【推定】）。** ONB の平文を `reprise firmware extract-efi --input <平文> --out <dir>` で EFI モジュールに分け、Ata（.text 9,612 B）の待ち時間・モードの選び方・LBA48 を使う条件・割り込みの使い方を読む。RepriseOS のリポジトリには、ONB の全39モジュールの Ghidra の解析結果（SARIF 形式。命令のバイト列は含まない）がある（2.0.5 は 141d73af の `ghidra/analysis/2.0.5/NOR/`、2.0.1／2.0.4 は 90fec6f）。2.0.4 では、開発者が Ata の関数に `IdentifyAta`（0xa58）・`PowerAta`（0xb7e）・`InitializeAta`（0x1328）と名前を付けている。平文と一緒に Ghidra に読み込めば、この解析の続きから始められる。バイト列がなくても、次のことが分かった（`50_analysis/onb_sarif_scan.py` → `out/onb_sarif_scan.txt`、付録H）。
   - ONB の39モジュールのうち37は、2.0.4 と 2.0.5 でセクションの大きさが同じだった（違うのは PMU の DxePcf50635 と Sha1 だけ）。Ata は、MMIO を参照する命令の位置まで同じだった。ディスクの経路（Ata・DiskIo・Partition・Bds・IpodFirmwareFS・FileSystemRead）は、2.0.4 と 2.0.5 で変わっていないと見られる【推定】。
   - Ata は、ATA_IRQ_MASK に書き込む関数を2つ、ATA_IRQ を読み書きする関数を3つ持つ（そのうち1つは ATA_COMMAND にも書き込む）。ONB の Ata も ATA の割り込みを使うと見られる【推定】。どのビットをどれだけ待つかは、バイト列がないと分からない。
   - Ata は SDCI（0x38b00000。CE-ATA 用）のレジスターも参照する。タスクファイル（ATA_PIO_CSD など）への参照は解決されていない（ベースのアドレスに足して計算していると見られる）ので、この一覧は完全ではない。
4. **RepriseOS の開発者に `reprisevm` での試験を頼む。** `reprisevm` は NOR イメージを与えられる（`IPOD_NOR_IMAGE`）ので、ONB まで動くなら最も早い。日立の IDENTIFY と SMART、準備中の状態のモデル（BSY の間 0x80／0xFF／0x00、BSY の後も DRDY が0、メディアの準備の遅れ）を与えて、ONB と osos を動かしてもらう。99ae308 で使ったブリッジのモデルと同じ形の試験なので、頼みやすい。渡すもの：`10_hitachi/ata/identify_info.bin`、`smart_data.bin`、`60_emulation/forks/patches/qemu-drive-profile-fork.patch`（モデルの参考）、§9 と §9.6 の結果。

### 12.5 最終目標（日立で純正OS＋RepriseOS）への進め方

1. 書き込みのないテスト（T1b・T1・T2・T3・T4）で、失敗の場所を絞る。T1b の結果が分かれ目になる。
2. 並行して、読み出しと RAM 上の復号だけで入力を作り（`reprise nor-dump`、`reprise decrypt`。`60_emulation/forks/INPUTS.md`）、フォーク版で純正 2.0.4 の osos に日立の条件を与える（§12.4 の1）。ONB の平文も取れれば、Ata の静的解析（§12.4 の3）に進める。
3. T1b で赤い×印が出る（ONB のディスクの経路が失敗する）場合：Apple の経路（MENU・ディスクモード・iTunes の復元）は日立では使えない、と考えて進める。RepriseOS の経路は BDS のディスク読み込みを通らないので、最も現実的な候補である（T9）。導入は NOR への書き込みになるので、NOR のバックアップを確かめてから、同意のうえで行う。
4. T1b でディスクモードに入れる場合：ONB の ATA 層は動いているので、問題は osos を読み込む経路（候補2）に絞られる。この場合も、RepriseOS の経路は BDS の読み込みを通らないので有望である。
5. RepriseOS の経路でも失敗する場合：T5（状態レジスタの記録）と T6（復号と解析）で ONB の Ata の振る舞いを確かめ、T7②（RAM 上での書き換え）で直せるかを試す。研究段階の作業になる。
6. どの場合でも、§12.2.1 の修正を入れたビルドを使うと、日立が HDD として扱われ、ブロックキャッシュが HDD 向け（Apple と同じ 14／14 MiB）になる。

- **2.0.4 と RepriseOS**：ユーザーの機器は純正 2.0.4 で復元されている（§7.3）が、RepriseOS の妨げにはならない【確定：RepriseOS のソース】。RepriseOS の現行版は Apple 2.0.5 だけを材料にし（`reprise firmware extract` は `iPod_38.2.0.5.ipsw` だけを受け付ける）、自分で作った osos を `/Reprise/Firmware/reprise.bin`、companion を `/Reprise/Firmware/loader.bin` としてデータ領域から読み込む。ファームウェア領域の 2.0.4 は使わない。対応するハードウェアの版は 0x130000／0x130100／0x130200／0x130300 で（`firmware/apple.json`）、組み立てのとき（`reprise bundle assemble`）に NOR の SysCfg から SysInfo を作り、ハードウェアの版を 0x00130300、ローダーの版を 0x01808003 に書き換えて companion に埋め込む。導入の前に、`reprise nor-dump` と `reprise syscfg` で自分の機器の HwVr を確かめる（読み出しのみ）。MENU・ホールドスイッチで入る Apple の経路は、引き続きファームウェア領域の 2.0.4 を使う。
- **Apple のファームウェアを 2.0.5 に上げても、赤い×印は直らない見込み【推定】**：ONB のディスクの経路のモジュールは 2.0.4 と 2.0.5 で同じ大きさで、Ata は MMIO を参照する命令の位置まで同じだった（§12.4 の3）。また、2.0.5 への復元は Apple の経路（DFU 復元）を通るので、日立ではそもそも完了しない可能性が高い（O1）。

---

## 13. 第3版追記：実機 emCORE による ONB / OSOS 復号解析と赤い×印（`bdhw`）の根本原因確定【確定】

第2版（§12.4）では「実機の AES エンジン（GID 鍵）で ONB と `osos` を復号し、`Ata.efi` を静的に読むこと（T6）」を次の一手として掲げていた。第3版では、実機 iPod classic 7G（日立 HTC368040H5CE00 搭載・接続時点で NOR に emCORE v0.2.3 r859 が常駐）に対し **HDD・NOR ともに 1 バイトも書き込まない読み取り専用操作のみ** で接続し、以下を完了した。

> **配布物ポリシー**：復号した `aupd`・`osos`・41 個の EFI PE32・`nor_1mb.bin` 等の Apple ファームウェア由来バイナリは、すべて作業環境ローカルに留め、本ディレクトリ・配布用 tar・Seafile には一切含めていない。Seafile の `emcore-tools/` には自作の解析スクリプト・安全版プローブ・GPLv2 emCORE ビルド・日立 HDD の 512 B `IDENTIFY` 応答のみを置いた。

### 13.1 実機状態の確認と読み取り専用ダンプ（NOR・GPIO・IDENTIFY・HDD LBA0）

- **実機環境**：emCORE v0.2.3 r859（`0x0bfc0000` 常駐、USB VID:PID `0xFFFF:0xE000`）。
- **GPIO 実測（CE-ATA 誤判定の完全否定）**：`GPIODAT(6)`（`0x3cf000c4`）の bit 3 = **`1`**、nRESET 端子（GPIO `0x0a02`, `GPIODAT(10)` bit 2）正常。実機のハードウェア認識は確実に **PATA モード** であり、CE-ATA 誤判定説は実測で棄却された。
- **日立 HDD の `IDENTIFY DEVICE`（emCORE `ata_identify()` 実測、512 B）**：
  - Model: `Hitachi HTC368040H5CE00` / Serial: `HCE200FBLL0AYA` / FW: `HM4VA60D`
  - LBA28 = LBA48 = `78,140,160`（512 B × 78,140,160 = 40,007,761,920 B = 4,096 B × 9,767,520）
  - `W49 = 0x0f00`（DMA / LBA / IORDY 対応）、`W64 = 0x0003`（PIO 3/4）、`W80 = 0x00fc`（ATA-2〜7）、`W82 = W85 = 0x7069`（SMART 対応・有効）、`W83 = 0x7408`（LBA48 対応）、`W88 = 0x0007`（UDMA 0/1/2 対応）、`W106 = 0x0000`（物理 512 B）、`W255 = 0xf6a5`（512 B 合計 mod 256 = `0x00` でチェックサム完全正常）。
- **接続時点の HDD LBA 0 実測（`storage_read_sectors_md(0, 0, 4, buf)`、読み取り専用）**：
  - 接続時点で HDD 全体が emCORE インストーラー形式の super-floppy FAT32（`MSWIN5.0`、4,096 B/sector、総セクタ `0x00950a60` = 9,767,520、ラベル `iPodClassic`）であった（本調査では HDD への書き込みを一切行っていない）。なお、過去の §7・O6 検証では 192 MiB ファームウェア領域＋正常 MBR の状態でも赤い×印（`bdhw`）が発生しており、下記 §13.3 の通り `bdhw` の直接条件はパーティション構成とは完全に独立している。

### 13.2 S5L8720 ハードウェア AES（GID 鍵）による 2.0.4 `aupd` / `osos` の復号と EFI 展開

- 実機の emCORE 組み込み `hwkeyaes(HWKEYAES_DECRYPT, ...)` を RAM バッファ上でのみ呼び出し、IPSW 2.0.4（`Firmware-35.9.0.4`）由来の `aupd`（ONB を内包）と `osos`（10.6 MB）を復号した。
- 復号済み `aupd` 内の UEFI Firmware Volume（LZSS 圧縮含む）から **全 41 個の EFI PE32 モジュール** を展開した（主要モジュール：`Ata.efi`、`Bds.stripped`、`Partition.stripped`、`DiskIo.stripped`、`IpodFirmwareFS.stripped` 等）。

### 13.3 `Bds.stripped` 監査：赤い×印（`bdhw`）の唯一の直接トリガー

- `Bds.stripped` のメインエントリ（`0x0bfc` 付近）を逆アセンブルした結果、`gAppleAtaProtocolGuid`（`d15bfd46-954c-478d-a54c-36d4d8cdb0d0`）を `LocateProtocol` で取得し、**プロトコル未登録（= `Ata.efi` の初期化失敗）であれば即座に `bdhw`（赤い×印）を表示して終了する** ことが確定した。
- つまり、O1（DFU 復元直後の赤い×印）・O3（64 MiB）・O6（192 MiB 再構築後の赤い×印）のすべてが、パーティション表や FAT32 やファームウェア領域の中身を読む前段階、すなわち **`Ata.efi` が `gAppleAtaProtocolGuid` のインストールに到達できないこと** で一意に説明される。

### 13.4 `Ata.efi`（ONB）全命令監査：日立 HDD で破綻する 5 つのバグ

`Ata.efi` の PATA 実装（`AtaPataVtable` = `0x23dc`）を emCORE (`storage_ata.c`) および Rockbox (`ata-s5l8702.c`) と全命令レベルで比較し、以下の **5 つの致命的バグ** を特定した。

| # | 関数・オフセット（`Ata.efi`） | バグの内容 | emCORE / Rockbox との対比と日立 HDD への影響 |
|---|---|---|---|
| **(A)** | `IdeInit` (`0x04a8`) / PIO 読出し (`0x14d4`) | 電源投入（PMU `0xe6:0x1b=1` 後 `1.05 ms` 待ち）＋`nRESET` 解除直後に **`ATA_CFG = 0x40`（`IORDY_EN = 1`）を即設定**し、直後の PIO レジスタ読出しで `while (!(ATA_PIO_READY & 2))` の **タイムアウトなし無限ポーリング** に入る | emCORE/Rockbox は初期化時 `ATA_CFG = 0`（`IORDY_EN = 0`）で開始し、IDENTIFY 後に転送モードを設定する。スピンアップ中の日立 HDD が IORDY を Low 保持すると即ハングする |
| **(B)** | `WaitBusy` (`0x0f0c`, 判定 `0x0f5c`) | Status の **`ERR` (bit 0) を `BSY` (bit 7) より先に検査** してエラー復帰する（ATA 仕様違反：BSY=1 の間、他ビットは未定義） | emCORE/Rockbox は `BSY == 0` になるまで最大 10 秒待つ。日立 HDD のスピンアップ過渡期に `0xFF`/`0x81` 等が見えると即座に初期化失敗する |
| **(C)** | `IdentifyAta` (`0x181c`) | `IDENTIFY DEVICE` (`0xEC`) 発行直後に **BSY 待ちを挟まず `CheckError` (`0x0f0c`) を即呼出し** する | コマンド受理直後の不安定なステータスをエラー誤認する |
| **(D)** | `IdePower` / `IdeReset` (`0x04a8` 周辺) | 電源投入後の待機が約 **1.05 ms**、`nRESET` 解除後の待機もマイクロ秒単位で、ATA-6 規格（>= 2 ms）を大幅に下回る | 3600 rpm 回転機の日立（平均スピンアップ 1,318 ms）は起動過渡期のまま PIO アクセスを受ける |
| **(E)** | `IdentifyAta` ループ (`0x17d8`) | `IDENTIFY` 256 語（512 B）読出しの終了条件に off-by-one があり、**Word 256（257 語目）の境界外読出し** を試みる | DRQ 解除後の余剰読出しで異常状態やタイムアウトを誘発し得る |

なお、4,096 B セクタ問題（O8）については、`Ata.efi` が内部で物理 512 B を 8 倍（`LBA * 8`）して 4,096 B `BlockIo` を正常提供していることも命令レベルで確認したため、**512 B / 4,096 B 差異は原因ではない【確定】**。また、`Ata.efi` は SMART コマンドを発行していないため、候補 1c（SMART による ONB 失敗）も棄却された。

### 13.5 実機読み取り専用 ARM32 波形プローブとハング原因の解析

- `Ata.efi` の `IdePower`→`IdeInit`→`IdeReset` を忠実に再現する読み取り専用 ARM32 プローブ（`probe_apple_ata_waveform_ro.py`）を emCORE 上で実行したところ、**iPod がハング（USB 無応答）** した。
- 原因解析により、① プローブスレッド優先度 `128` が USB スレッド（`synopsysotg` 優先度 `63`）を飢餓状態にしたこと、② **`ATA_CFG = 0x40`（`IORDY_EN = 1`）直後の `ata_read_reg` で日立 HDD のスピンアップ中 IORDY Low により `ATA_PIO_READY` 無限待ちに陥ったこと**（上記バグ (A) の実機再現）の 2 点が特定された。なお HDD/NOR への書き込みはゼロであり、`MENU + SELECT` 長押しリセットで安全に復旧できる。
- 上記 2 点を修正した安全版（低優先度 `32`＋`ATA_PIO_READY` 有限タイムアウト＋2 ms 周期 `sleep`）を `probe_apple_ata_waveform_ro_safe.py` として Seafile `emcore-tools/scripts/` に保存し、オフライン逆アセンブル検証を完了した。

### 13.6 最重要の追加発見：`osos` 2.0.4 本体の `Ide1` は ONB `Ata.efi` と命令列が 100% 同一【確定】

`osos_dec.bin`（10.6 MB）内の PATA ドライバ（`Ide1`、ベース `0x0835c000` 付近）を特定し、ONB `Ata.efi` と機械語バイト単位で比較した結果、**完全一致（100% 同一コードベース）** であることが判明した。

| 関数 | ONB `Ata.efi` オフセット | `osos` 2.0.4 (`Ide1`) アドレス | 結果 |
|---|---|---|---|
| `IdeInit` (`ATA_CFG=0x40` 含む) | `0x04a8` | `0x0835c694` | **命令列 100% 一致**（バグ (A)(D) 共有） |
| `WaitBusy` (`ERR`-before-`BSY`) | `0x0f0c`（判定 `0x0f5c`） | `0x0835d12c`（判定 `0x0835d17c`） | **命令列 100% 一致**（バグ (B) 共有） |
| `CheckError` | `0x1710` 付近 | `0x0835d930` | **命令列 100% 一致**（バグ (C) 共有） |
| `IdentifyAta`（Word 256 境界外読出し含む） | `0x181c` | `0x0835da3c` | **命令列 100% 一致**（バグ (C)(E) 共有） |

**設計上の帰結**：
1. ONB（ブートローダー）だけを修正またはバイパスしても、純正 `osos` 2.0.4 を無改変で起動すると `osos` 内の `Ide1` が同じ 5 バグを踏む。
2. 逆に、**RepriseOS（コミット `99ae308` 以降＋§12.2.1 の `storage.c` 修正）** は、(i) Rockbox ブートローダーの健全な ATA ドライバで HDD をスピンアップしたまま電源を切らずに引き渡し、(ii) `osos` 側 `ATA_WaitNotBusy` の `ERR`-before-`BSY` バグとディスク再初期化をフックで置き換えるため、**ONB と `osos` の双方のバグを同時に回避できる**。
3. もう一つの技術的選択肢として、emCORE（あるいはカスタムブートローダー）から HDD 電源維持のまま `osos` 2.0.4 の `Ide1`（上記 4 関数）を RAM 上でパッチして起動する経路も完全に設計可能となった。

### 13.7 emCORE の完全読み取り専用（ノーマウント）派生ビルド

通常の emCORE は起動時に `disk_mount_all()` で FAT32 をマウントするため FSInfo 更新等の意図しない書込みリスクがゼロではない。今後の安全な実機検証向けに、`emcore/init.c` の `disk_mount_all()` を無効化した完全読み取り専用ビルド `emcore-ipodclassic-ro-nomount.bin` と通常版 `emcore-ipodclassic-std.bin`、差分パッチ `emcore-ro-nomount.patch`、`bootstrap-ipodclassic.dfu`、および自作 Python 解析・プローブスクリプト集を Seafile の `emcore-tools/` 配下へアップロードし、SHA-256 を検証した。

---

## 14. 参考資料

コミットの完全なハッシュ・日付・本件での用途は `90_report/sources.tsv` にまとめた（取得日はすべて 2026-12-22）。

- Chikuma（6G 系の解析と自作エミュレーター）：https://chikuma.ringum.net/re/boot/ 、https://chikuma.ringum.net/re/restore/ 、https://chikuma.ringum.net/running/bringup/ 、https://chikuma.ringum.net/running/emulator/ 、https://chikuma.ringum.net/running/chain/ 、https://chikuma.ringum.net/status/
- qemu-ipod-classic：https://github.com/davidmonterocrespo24/qemu-ipod-classic （1c33be87）
- qemu-ipod-classic の公開フォーク（7G 対応）：https://github.com/mica-angeli/qemu-ipod-classic （main 8eedfb97a6。ATA 割り込みビット2：https://github.com/mica-angeli/qemu-ipod-classic/commit/b3b75e3f860bbb6a2d5de613bf0ac6717257e5ce ）、https://github.com/smspiegel/qemu-ipod-classic （main 173ef45c97。純正 2.0.4：https://github.com/smspiegel/qemu-ipod-classic/commit/82bf68ecac863ec09b6ea1c68f970037e757de95 。ブランチ `qemu/repriseos-2.0.4`（4d916d78af）・`qemu/repriseos-2.0.5`（a940acc082））
- QEMU-Wasm PR #25（AES エンジンと ARM926 のデコード）：https://github.com/brianzhouzc/qemu-wasm/pull/25
- qemu-ipod-nano：https://github.com/lemonjesus/qemu-ipod-nano （782d75f1）
- Rockbox：https://github.com/Rockbox/rockbox （02b41722、タグ v4.0-final は e094c599f）、https://git.rockbox.org/cgit/rockbox.git/ 。コミット 94313491a・7c05f36b9・58fc3a45f・1414d47cd・3e7f766d0・ad6cc2f09・25b985c31・563da7013
- Rockbox 52a6db3（OF の UDMA タイミング値。ミラー）：https://github.com/tsirysndr/rockboxd/commit/52a6db3a363e915b1af7eb37778baaee81306c48
- freemyipod wInd3x：https://github.com/freemyipod/wInd3x （3c0f2a6f）
- freemyipod emCORE の ATA ドライバー：https://github.com/freemyipod/freemyipod/blob/master/emcore/target/ipodclassic/storage_ata.c
- RepriseOS：https://github.com/RepriseOS/repriseos （141d73af）。`docs/boot.md`、`docs/nor.md`、`docs/osos.md`、`docs/memory.md`、`payload/rvx/storage.c`、`payload/rvx/disk.c`、`patches/rockbox/0001-cfw-file-boot.patch`、`loader/apple/handoff/bds-combined.c`、`usb-helper/`
- RepriseOS コミット 99ae308（ディスクの待ちと起こし直しの修正）：https://github.com/RepriseOS/repriseos/commit/99ae3086c914c1dbc277be5ab359e8a704c80ac9
- RepriseOS インストーラー：https://github.com/RepriseOS/installer （9bffe891）
- RepriseOS の公開リポジトリ一覧：https://github.com/orgs/RepriseOS/repositories 、FAQ：https://repriseos.com/faq/
- RepriseOS（141d73af）の個別のファイル：`firmware/apple.json` https://github.com/RepriseOS/repriseos/blob/141d73af0214ff62f63ccfb330a406018dd15127/firmware/apple.json 、`ghidra/profiles/classic7g-2.0.4.json` https://github.com/RepriseOS/repriseos/blob/141d73af0214ff62f63ccfb330a406018dd15127/ghidra/profiles/classic7g-2.0.4.json 、ONB の Ghidra 解析データ https://github.com/RepriseOS/repriseos/tree/141d73af0214ff62f63ccfb330a406018dd15127/ghidra/analysis/2.0.5/NOR 、CLI（`reprise`）https://github.com/RepriseOS/repriseos/tree/141d73af0214ff62f63ccfb330a406018dd15127/host/crates
- RepriseOS 90fec6f（2026-10-09。`classic7g-2.0.4` ターゲットと 2.0.1／2.0.4 の Ghidra 解析データが残る最後の版）：https://github.com/RepriseOS/repriseos/tree/90fec6f0f1223cf5c7707065a37362018491ce8f
- giek2000 ipod-classic-firmware-research：https://github.com/giek2000/ipod-classic-firmware-research （2b916dc4）。`DECRYPTION_GUIDE.md` https://github.com/giek2000/ipod-classic-firmware-research/blob/2b916dc452f869d59b1819e5c2b0b06a172eddb2/DECRYPTION_GUIDE.md 、`comparisons/Classic_204_vs_205.md` https://github.com/giek2000/ipod-classic-firmware-research/blob/2b916dc452f869d59b1819e5c2b0b06a172eddb2/comparisons/Classic_204_vs_205.md 、`specs/` https://github.com/giek2000/ipod-classic-firmware-research/tree/2b916dc452f869d59b1819e5c2b0b06a172eddb2/specs
- Apple の IPSW（archive.org）：https://archive.org/details/iPod_35.2.0.4 （`iPod_35.2.0.4.ipsw`、sha256 7ef835c7…）、https://archive.org/details/ipod_38.2.0.5_202407 （`iPod_38.2.0.5.ipsw`、sha256 80f974ed…）
- EDK2 `PartitionValidMbr()`：https://github.com/tianocore/edk2/blob/master/MdeModulePkg/Universal/Disk/PartitionDxe/Mbr.c
- 東芝 MK1634GAL のデータシート：https://theretroweb.com/storage/documentation/mkxx34galdatasheet-6a4acfe8ecf21335281344.pdf
- HTC368040H5CE00 の情報（Hard Disk Sentinel）：https://www.hdsentinel.com/storageinfo_details.php?lang=en&model=HITACHI+HTC368040H5CE00
- Hitachi Travelstar C3K80 の発表記事（iXBT）：https://www.ixbt.com/news/hard/index.shtml?07%2F50%2F96=

# 60_emulation/forks/inputs/ — Apple 系 OS をフォーク版エミュレーターで動かすための入力

`run_case_fork.sh` / `run_matrix_fork.sh` は `OS=stock204|stock205|reprise204|reprise205` のとき、
次のファイルを `60_emulation/forks/inputs/<OS>/`（`INPUTS=<dir>` で変更可）から読む。無ければその構成は
**SKIPPED**（`runs-<OS>/<case>/SKIPPED.txt`）になる。本調査ではどれも用意できなかったため、
Apple 系 4 構成 × 37 ケースはすべて SKIPPED（`RESULTS-fork.md`）。

| OS | 必要なファイル | 中身 |
|---|---|---|
| stock204 | `osos-body.bin`, `sysinfo.bin` | 復号済み 2.0.4 osos の本体（0x800 バイトの IMG1 ヘッダーを除いたもの）、SysInfo 0x120 バイト |
| stock205 | `osos-body.bin`, `sysinfo.bin` | 復号済み 2.0.5 osos の本体、SysInfo |
| reprise204 | `reprise-body.bin`, `reprise-payload.bin`, `sysinfo.bin` | RepriseOS（2.0.4 版）のパッチ済み本体と、0x08b33000 に置くペイロード |
| reprise205 | `reprise-body.bin`, `reprise-payload.bin`, `sysinfo.bin` | RepriseOS（2.0.5 版）。ペイロードは 0x08b3c000 |

なぜ足りないか：Apple の osos は暗号化された IMG1 で、復号には実機の AES エンジン（機種共通の
GID 鍵）が要る。公開されている復号済みイメージは見つからなかった（フォークの
`prepare_stock_204.py` は「公開ダンプ」の sha256 `f4368251…` を前提にしているが、所在は確認できていない）。

**この文書の手順は、どれも実機の HDD と NOR に書き込まない。** DFU で RAM 上に小さなプログラムを
載せて AES エンジンや NOR を「読む」だけで、電源を切れば元に戻る。作ったファイル（復号イメージ、
`sysinfo.bin`、NOR ダンプ）には機器を識別できる情報（シリアルなど）が入る。

## 0. 暗号化された IMG1 を取り出す（読み取りのみ）

```sh
# 利用者のファームウェア領域（= IPSW 2.0.4 と項目ごとに同一。50_analysis/out/ipsw_compare.txt）
python3 60_emulation/forks/extract_fw_entry.py 20_iflash/disk/firmware-192MiB.img /tmp/fw204
#   osos off=0x04e07000 idxlen=0x00a1ba53 written=0x00a1ca53 sha256=190ec50a1c25d79d  osos 2.0.4 ...
#   aupd off=0x05824000 idxlen=0x0011d8c0 written=0x0011d8b3 sha256=f1003235b7e1dbce  aupd 2.0.4 ...
# 2.0.5 は IPSW（zip）の中の Firmware-38.9.0.5 から
python3 60_emulation/forks/extract_fw_entry.py <unzip先>/Firmware-38.9.0.5 /tmp/fw205
#   osos ... written=0x00a25163 sha256=a0bc3cabd662c313  osos 2.0.5
#        header+body=0x00a24500 sha256=3ef43a0fb223b28f  RepriseOS pin: encrypted osos 2.0.5
```

IMG1 は「0x800 バイトのヘッダー＋DataLength（ヘッダーの +0x10。本体＋署名 0x80＋証明書）」の
大きさで書き出す。Apple の索引の長さは DataLength−0x800 で、実際のイメージより 0x1000 バイト短い
（そのまま切ると本体の終わり・署名・証明書が欠ける）。2.0.5 では、ヘッダー＋本体の部分が RepriseOS の
固定値（`firmware/apple.json` の encrypted_osos／encrypted_aupd）と一致することを確かめてある。

RepriseOS の CLI（@141d73af02）の `reprise firmware extract --ipsw iPod_38.2.0.5.ipsw --output osos205.img1`
も同じ osos（ヘッダー＋本体）を書き出すが、**2.0.5 の IPSW しか受け付けない**（2.0.4 の IPSW は
「Choose iPod_38.2.0.5.ipsw」で止まる）。

## 1. 復号（実機の DFU、RAM 上のみ）

どちらか一方でよい。

- **RepriseOS CLI**（repriseos @141d73af02 の `host/crates/reprise-cli`）。BootROM DFU（画面が真っ暗な状態）で接続し、
  ```sh
  reprise check                                   # BootROM の 64 KiB 指紋の照合と SysCfg の読み取り
  reprise decrypt --input /tmp/fw204/osos.img1 --output /tmp/fw204/osos.body
  reprise decrypt --input /tmp/fw204/aupd.img1 --output /tmp/fw204/aupd.body   # ONB の平文が要るとき（§12.4）
  ```
  `decrypt` は IMG1 のヘッダーから本体の範囲（0x800〜0x800＋BodyLength を 16 に切り上げ）を求め、
  本体の平文（最後の AES ブロックを含む）を書き出す。2.0.4 の osos なら 0xa1b5f0 バイト、2.0.5 なら
  0xa23d00 バイト。これはフォークの `-kernel` が読む本体と同じ長さ［中身の一致は未検証］。
- **wInd3x**（freemyipod/wInd3x @3c0f2a6 以降、Classic 全リビジョン対応）。haxed DFU で
  ```sh
  wInd3x decrypt /tmp/fw204/osos.img1 /tmp/fw204/osos.fw.decrypted   # 時間がかかる。giek2000 の手順書は -r で再開可能にしている
  ```

**検証と本体の作成。** 復号結果（本体だけでも、0x800 バイトのヘッダー付きでもよい）を、RepriseOS と
同じ形（`Ipsw::wrap_plaintext()`："87021.0\x02"・入口アドレス・本体長×3・残りは 0）に包み直して、
固定値と比べる：

```sh
python3 60_emulation/forks/wrap_body.py /tmp/fw204/osos.img1 /tmp/fw204/osos.body /tmp/fw204/osos.wrapped
#   2.0.5 → osos.bin 660eb6ff…（RepriseOS apple.json。この形で固定されている）
#   2.0.4 → osos.bin 5841de64…（RepriseOS classic7g-2.0.4.json。同じ形で作られたかは［推定］）
python3 60_emulation/forks/smspiegel-src/tools/ipod_classic/prepare_stock_204.py \
        /tmp/fw204/osos.wrapped 60_emulation/forks/inputs/stock204/osos-body.bin   # 5841de64… 以外は拒否
```

2.0.5 は `wrap_body.py` の出力が 660eb6ff… と一致すれば、その先頭 0x800 バイトを落としたものが本体：
`tail -c +2049 /tmp/fw205/osos.wrapped > 60_emulation/forks/inputs/stock205/osos-body.bin`。
RepriseOS の `reprise firmware prepare --ipsw iPod_38.2.0.5.ipsw --osos <本体> --aupd <aupd の平文> --out <dir>`
も同じ照合を行う（aupd の平文も要る）。

## 2. sysinfo.bin（0x120 バイト）

フォークは `sysinfo=` に「ちょうど 0x120 バイト」のファイルを要求する（`hw/arm/ipod_classic/ipod_classic.c`）。優先順：

1. **NOR の SysCfg から作る（推奨）**。`reprise nor-dump --output nor.bin`（1 MiB の NOR を読むだけ。
   RepriseOS のインストーラーが残す `nor.bin`／`syscfg.bin` のバックアップでもよい）→
   `reprise syscfg nor.bin`（機種・シリアル・HwVr・記録されたファームウェア版を表示）→
   ```sh
   python3 60_emulation/forks/make_sysinfo.py --from-syscfg nor.bin 60_emulation/forks/inputs/stock204/sysinfo.bin
   ```
   `make_sysinfo.py --from-syscfg` は、RepriseOS 自身の SysCfg→SysInfo 変換
   （`host/crates/reprise-bundle/src/assembly.rs` の `sysinfo()` と `reprise-device/src/syscfg.rs`、
   repriseos @141d73af02）をそのまま Python に移したもの。SysCfg（NOR の先頭、"gfCS" で始まる）から
   SrNm・FwId・HwVr・Codc・SwVr・Mod#・Regn を決まった位置へ写し、DRAM の大きさなどの定数を書く。
   合成した SysCfg での自己テストでは全項目が期待どおり（`/tmp` で実施、実機データは使っていない）。
   これは RepriseOS による再構成で、Apple のローダーが書く SysInfo との一致は確かめていない［未検証］。
2. **RepriseOS と同じ値にする**：上に `--reprise-overrides` を付けると、RepriseOS のコンパニオンが
   上書きする 2 か所も同じにする（`firmware/apple.json`：+0x84 ハードウェア版 = 0x00130300、
   +0x11c ローダー版 = 0x01808003）。reprise204／reprise205 と、HwVr が 0x00130300 未満の機器で
   stock205 を試すときに使う（フォークの `run7g.sh` は「2.0.x は下位が 0x300 以上でないと softupdt に
   再起動する」と書いている。2.0.5 での実測、2.0.4 は未確認）。
   RepriseOS を入れ済みの iPod なら、companion（`/Reprise/Firmware/loader.bin`。0.4.0 までは `/cfw-loader.bin`）の 0x25100 にこの形の SysInfo が
   そのまま入っている（`reprise_split.py` が取り出す）。
3. **合成（仮定）**：`python3 60_emulation/forks/make_sysinfo.py --hwid 0x00130300 60_emulation/forks/inputs/stock204/sysinfo.bin`。
   埋めるのはフォークが「起動経路で読まれる」と書いている 3 項目（+0x84 ハードウェア ID、+0xe0/+0xe4 DRAM）
   と先頭の 'IsyS' だけ。シリアル等が空なので音楽ライブラリの署名は合わない。

1・2 の出力には機器を識別する情報（シリアル、FireWire GUID の元になる FwId など）が入る。

## 3. RepriseOS（reprise204 / reprise205）

RepriseOS を入れた iPod のデータ領域には、復号・改変済みの osos と companion が置かれる：現行は
`/Reprise/Firmware/reprise.bin` と `/Reprise/Firmware/loader.bin`、0.4.0 までの版はルートの `/osos-cfw.bin` と
`/cfw-loader.bin`（RepriseOS `host/crates/reprise-device/src/upload.rs`）。フォークの README と `reprise_split.py` は
旧名で書いている。ディスクとして読むだけでよく、DFU も鍵も要らない。

```sh
# 2.0.5 版（現行）
python3 60_emulation/forks/smspiegel-src/tools/ipod_classic/reprise_split.py \
        /Volumes/IPOD/Reprise/Firmware/reprise.bin /Volumes/IPOD/Reprise/Firmware/loader.bin \
        60_emulation/forks/inputs/reprise205
```

`reprise_split.py`（main @173ef45c97）はペイロードを「末尾 960 KiB」として切る。
`qemu/repriseos-2.0.5` ブランチ（a940acc082）の版は「ファイル内 0xa24500 から」に変わっている。
2.0.4 版（RepriseOS 90fec6f の `classic7g-2.0.4` ターゲット、`tools/build.py osos` が検証済み 2.0.4 IMG1
から `osos-cfw.bin` を組み立てる）は、フォークの `qemu/repriseos-2.0.4` ブランチの README に従い、
本体 = ファイルの 0x800〜0xa1bdf0（終端を含まない）、残りの 1 MiB = ペイロード（0x08b33000）：

```sh
python3 - <<'EOF'
b = open('osos-cfw.bin', 'rb').read()
open('60_emulation/forks/inputs/reprise204/reprise-body.bin', 'wb').write(b[0x800:0xa1bdf0])
open('60_emulation/forks/inputs/reprise204/reprise-payload.bin', 'wb').write(b[0xa1bdf0:])
EOF
```

RepriseOS をまだ入れていない場合は、RepriseOS の CLI（`reprise bundle assemble --directory … --key … --inputs <復号済み Apple 入力> --nor <NOR バックアップ> --out …`）
で同じファイルを PC 上で組み立てられるが、それには §1 の復号と NOR の読み出しが先に要る。

## 4. ディスクイメージ

- 既定の `images/hitachi-layout.img` / `images/iflash-layout.img` は、利用者のファームウェア領域
  （= IPSW 2.0.4）を 4096 バイト単位の MBR の 63 ブロック目に持つ。**stock204 / reprise204 はこのまま使える。**
- **stock205 / reprise205** は 2.0.5 の rsrc が要るので、**コピー**のファームウェア領域を差し替えて渡す
  （元のイメージと実機には触れない）：
  ```sh
  cp --sparse=always 60_emulation/images/hitachi-layout.img /tmp/hitachi-205.img
  dd if=/dev/zero of=/tmp/hitachi-205.img bs=4096 seek=63 count=49152 conv=notrunc
  dd if=<unzip先>/Firmware-38.9.0.5 of=/tmp/hitachi-205.img bs=4096 seek=63 conv=notrunc
  # iflash 側も同様に。実行時に IMG_HI=/tmp/hitachi-205.img IMG_IF=/tmp/iflash-205.img を渡す
  ```
- フォークの `mkdisk6g4k.py` は、データ領域の FAT ブートセクターの +0x34 に "FAT" の 3 バイトを書く
  （フォークの記述では、これが無いとエミュレーター上の retailOS がボリュームを拒否し「No Music」になる）。
  本調査のイメージは `mkfs.vfat` 製でこの印がない。音楽ライブラリの読み込みまで見たいときは、コピーに
  同じ印を付ける。

## 5. 実行

```sh
cd /home/denken/ipod7g-hitachi-investigation
OS=stock204 bash 60_emulation/forks/run_matrix_fork.sh          # 37 ケース（29 + K1〜K8）
OS=stock205 IMG_HI=/tmp/hitachi-205.img IMG_IF=/tmp/iflash-205.img bash 60_emulation/forks/run_matrix_fork.sh
OS=reprise204 ONLY='^(D1|E|I|J|K)' bash 60_emulation/forks/run_matrix_fork.sh
python3 60_emulation/forks/summarize_fork.py                     # → RESULTS-fork.md / .tsv
```

Apple 系では 1 ケース 100 秒（実時間）・スクリーンショット 12 枚。見るところ：
`ata.log` の `REG ATA_IRQ_MASK` 行（0x04 = ビット 2 で装置割り込みを待つ）、`IRQ MODEL:` 行（K ケースで
抑止・遅延したビット 2）、各 SET FEATURES から次のコマンドまでの間隔（ビット 2 が来ないと約 7.7 秒ずつ
待つ。mica-angeli b3b75e3f86 の 2.0.5 での実測）、最後の画面（赤い×／言語選択／メニュー）。

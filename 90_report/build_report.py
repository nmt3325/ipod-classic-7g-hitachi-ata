#!/usr/bin/env python3
"""Assemble $ROOT/REPORT.md from the report parts and the generated appendices.

Inputs (all relative to $ROOT):
  90_report/REPORT_part1.md, REPORT_part2.md, REPORT_part3.md   hand-written text
  50_analysis/out/identify_words.tsv     -> Appendix A (all 256 IDENTIFY words)
  60_emulation/runs/RESULTS.md           -> Appendix B (emulation results)
  50_analysis/out/smart_compare.md       -> Appendix C (SMART)
  50_analysis/out/disk_compare.md        -> Appendix D (disk structure)
  50_analysis/out/reprise_storage_fix_test.txt, reprise_layout_check.txt
                                         -> Appendix E (RepriseOS checks)
  60_emulation/forks/RESULTS-fork.md     -> Appendix F (fork emulator results)
  50_analysis/out/ipsw_compare.txt       -> Appendix G (firmware partition vs. IPSW)
  50_analysis/out/onb_sarif_scan.txt     -> Appendix H (ONB Ghidra SARIF scan)
Usage: python3 90_report/build_report.py
"""
import csv
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'REPORT.md'


def read(rel):
    return (ROOT / rel).read_text(encoding='utf-8')


def demote(md, levels=2):
    """Shift markdown headings down by `levels`, leaving fenced code alone."""
    out, fence = [], False
    for line in md.splitlines():
        if line.startswith('```'):
            fence = not fence
        elif not fence:
            m = re.match(r'^(#{1,6}) ', line)
            if m:
                line = '#' * min(6, len(m.group(1)) + levels) + line[len(m.group(1)):]
        out.append(line)
    return '\n'.join(out).strip() + '\n'


def appendix_a():
    rows = list(csv.DictReader(open(ROOT / '50_analysis/out/identify_words.tsv',
                                    encoding='utf-8'), delimiter='\t'))
    assert len(rows) == 256, len(rows)
    lines = [
        '## 付録A：IDENTIFY の全256語（日立と iFlash）',
        '',
        '出典：`10_hitachi/ata/identify_info.bin`、`20_iflash/ata/identify_info.bin`（Rockbox のデバッグメニューで取得）。'
        '`50_analysis/identify_compare.py` が生成した `50_analysis/out/identify_words.tsv` をそのまま表にした。'
        '「差」の * は値が違う語。意味の欄は ATA/ATAPI-7 の名称（英語のまま）。デコード結果は `identify_decoded.md`。',
        '',
        '| 語 | 日立 | iFlash | 差 | 意味 |',
        '|---|---|---|---|---|',
    ]
    for r in rows:
        meaning = (r['meaning'] or '').replace('|', '\\|')
        lines.append(f"| {r['word']} | `{r['Hitachi']}` | `{r['iFlash']}` | {r['diff']} | {meaning} |")
    return '\n'.join(lines) + '\n'


def appendix_text(title, intro, rel):
    return f'## {title}\n\n{intro}\n\n' + demote(read(rel))


def appendix_e():
    parts = ['## 付録E：RepriseOS のコードによる検査の出力', '',
             '`50_analysis/run_reprise_storage_fix_test.sh` と `50_analysis/run_reprise_layout_check.sh` の出力（§10.1 K9、§12.2.1、§12.2.3）。', '']
    for rel in ('50_analysis/out/reprise_storage_fix_test.txt',
                '50_analysis/out/reprise_layout_check.txt'):
        parts += [f'### `{rel}`', '', '```', read(rel).rstrip('\n'), '```', '']
    return '\n'.join(parts)


def appendix_code(title, intro, rel):
    """Appendix that shows a plain-text output file verbatim in a code block."""
    text = read(rel).rstrip('\n')
    assert '```' not in text, rel
    return f'## {title}\n\n{intro}\n\n```\n{text}\n```\n'


def toc(md):
    items, fence = [], False
    for line in md.splitlines():
        if line.startswith('```'):
            fence = not fence
        elif not fence and line.startswith('## ') and line[3:] != '目次':
            items.append('- ' + line[3:].strip())
    return '## 目次\n\n' + '\n'.join(items) + '\n\n'


def main():
    body = read('90_report/REPORT_part1.md').rstrip('\n') + '\n'
    body += read('90_report/REPORT_part2.md').rstrip('\n') + '\n'
    body += read('90_report/REPORT_part3.md').rstrip('\n') + '\n'
    appx = '\n---\n\n'.join([
        appendix_a(),
        appendix_text('付録B：エミュレーションの全結果',
                      '`60_emulation/summarize_runs.py` が生成した `60_emulation/runs/RESULTS.md`（29ケース）。各ケースのログと画面は `60_emulation/runs/<ケース>/` にある。',
                      '60_emulation/runs/RESULTS.md'),
        appendix_text('付録C：SMART の比較',
                      '`50_analysis/smart_parse.py` が生成した `50_analysis/out/smart_compare.md`。',
                      '50_analysis/out/smart_compare.md'),
        appendix_text('付録D：ディスク構造の比較',
                      '`50_analysis/disk_compare.py` が生成した `50_analysis/out/disk_compare.md`（詳細な値は `disk_compare.json`）。',
                      '50_analysis/out/disk_compare.md'),
        appendix_e(),
        appendix_text('付録F：フォーク版エミュレーターでの結果',
                      '`60_emulation/forks/summarize_fork.py` が生成した `60_emulation/forks/RESULTS-fork.md`（§9.6）。'
                      'エミュレーターは smspiegel/qemu-ipod-classic（173ef45c97）に `60_emulation/forks/patches/qemu-drive-profile-fork.patch` を当てたもの。'
                      '各ケースのログと画面は `60_emulation/forks/runs-<OS>/<ケース>/` にある。'
                      'Apple の OS（stock204・stock205）と RepriseOS（reprise204・reprise205）は、入力（復号した osos など。`60_emulation/forks/INPUTS.md`）がないので実行していない（SKIPPED）。',
                      '60_emulation/forks/RESULTS-fork.md'),
        appendix_code('付録G：ファームウェア領域と IPSW の比較',
                      '`50_analysis/ipsw_compare.py` の出力（`50_analysis/out/ipsw_compare.txt`。§7.3、§10.3）。'
                      'IPSW は archive.org から取得した（`30_reference/ipsw/`。配布用の tar には含めていない）。',
                      '50_analysis/out/ipsw_compare.txt'),
        appendix_code('付録H：ONB の Ghidra 解析データの比較',
                      '`50_analysis/onb_sarif_scan.py` の出力（`50_analysis/out/onb_sarif_scan.txt`。§12.4 の3）。'
                      'RepriseOS のリポジトリにある ONB の Ghidra の解析結果（SARIF 形式。命令のバイト列は含まない）から、モジュールごとのセクションの大きさ、Ata の関数名と MMIO の参照を取り出した。'
                      '2.0.1／2.0.4 は 90fec6f、2.0.5 は 141d73af の版を使った。',
                      '50_analysis/out/onb_sarif_scan.txt'),
    ])
    doc = body + '\n---\n\n' + appx
    anchor = '\n## 0. 結論の要約\n'
    assert doc.count(anchor) == 1
    doc = doc.replace(anchor, '\n' + toc(doc) + '---\n' + anchor, 1)
    doc = doc.rstrip('\n') + '\n'
    OUT.write_text(doc, encoding='utf-8')
    data = doc.encode('utf-8')
    print(f'{OUT}: {len(data)} bytes, {doc.count(chr(10))} lines, sha256 {hashlib.sha256(data).hexdigest()}')


if __name__ == '__main__':
    main()

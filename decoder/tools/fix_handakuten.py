"""半濁点グリフ（ぷ・ぴ・ぺ・ピ）の対応表修正。

OCRベースの自動同定は 11x12px で半濁点゜と濁点゛を区別できず、半濁点付きの実グリフを
対応する濁点字（ぶ/び/べ/ビ）へ誤割当てしていた（濁点字側はコードが重複状態になっていた）。
実グリフのビットマップを直読し、マーク形状（丸=半濁点）で確定。さらにスクリプト本文中の
出現語でも裏付けた。

確定根拠（ビットマップ直読＋本文文脈、マーク形状で判定）:
  ぷ: 0x06B1 旧'ぶ'。0x06B0(ぶ,縦2点゛) との対で丸゜。対照 ば0x0718/ぱ0x0719。
  ぴ: 0x071B 旧'び'。0x071A(び,縦2点゛) との対で丸゜。本文「だだっぴろい」「ぴしりと」。
  ぺ: 0x06CF 旧'べ'。0x0640・0x06CE(べ,縦2点゛) と異なり丸゜。本文「いっぺん」「ぺったんこ」。
  ピ: 0x0025 旧'ビ'。0x063D(ビ,縦2点゛) との対で丸゜。本文「スピード」（0x063D は「ビジネス/サービス」=ビ）。
  ※ ぽ(0x071D)・ペ(0x006A)・プ(0x063F)・ポ(0x0642) は元から正しく半濁点で同定済み。
    濁点字（ぶ/び/べ/ビ/ボ 等）は変更なし。

→ 半濁点付きの実グリフが全て正しい字に揃う（基底かなからの合成は不要）。
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

CHARMAP_DIR = Path(__file__).resolve().parent.parent / "out" / "gfx" / "font" / "charmap"

# code(int) -> 正しい文字。半濁点/濁点の誤同定を実グリフ直読で確定。
FIXES = {
    0x06B1: "ぷ",  # 旧 'ぶ' : 実際は半濁点゜付き → ぷ（0x06B0 が ぶ を保持）
    0x071B: "ぴ",  # 旧 'び' : 実際は半濁点゜付き → ぴ（0x071A が び を保持）
    0x06CF: "ぺ",  # 旧 'べ' : 実際は半濁点゜付き → ぺ（0x0640/0x06CE が べ を保持）
    0x0025: "ピ",  # 旧 'ビ' : 実際は半濁点゜付き → ピ（0x063D が ビ を保持）「スピード」
}


def main() -> None:
    by_code_path = CHARMAP_DIR / "charmap_by_code.json"
    full_path = CHARMAP_DIR / "kamaitachi_charmap_full.json"
    summary_path = CHARMAP_DIR / "charmap_summary.json"
    csv_path = CHARMAP_DIR / "coverage_report.csv"

    # 1) 正本 charmap_by_code.json を更新
    by_code = json.loads(by_code_path.read_text(encoding="utf-8"))
    for code, ch in FIXES.items():
        key = f"0x{code:04X}"
        old = by_code.get(key)
        by_code[key] = ch
        print(f"by_code {key}: {old!r} -> {ch!r}")
    by_code_path.write_text(
        json.dumps(by_code, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )

    # 2) char->code（代表1件）を整合的に再構築
    inv: dict[str, list[str]] = {}
    for key, ch in by_code.items():
        inv.setdefault(ch, []).append(key)
    for ch in inv:
        inv[ch].sort()

    old_full = json.loads(full_path.read_text(encoding="utf-8"))
    new_full: dict[str, str] = {}
    for ch, codes in inv.items():
        prev = old_full.get(ch)
        new_full[ch] = prev if prev in codes else codes[0]
    ordered = {}
    for ch in old_full:
        if ch in new_full:
            ordered[ch] = new_full[ch]
    for ch in new_full:
        if ch not in ordered:
            ordered[ch] = new_full[ch]
    full_path.write_text(
        json.dumps(ordered, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    added = sorted(set(new_full) - set(old_full))
    removed = sorted(set(old_full) - set(new_full))
    print(f"full.json added chars: {added}")
    print(f"full.json removed chars: {removed}")

    # 3) coverage_report.csv の該当行を更新（手動ビットマップ確定）
    with csv_path.open(encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        rows = list(reader)
    header = rows[0]
    col = {name: i for i, name in enumerate(header)}
    for row in rows[1:]:
        try:
            code = int(row[col["code"]], 16)
        except ValueError:
            continue
        if code in FIXES:
            row[col["char"]] = FIXES[code]
            row[col["tier"]] = "high"
            row[col["method"]] = "bitmap-visual"
            row[col["confidence"]] = "1.000"
            row[col["shape_sim"]] = ""  # 旧字に対する値のため無効化
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerows(rows)

    # 4) charmap_summary.json を CSV から再集計
    tiers: dict[str, int] = {}
    with csv_path.open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            tiers[r["tier"]] = tiers.get(r["tier"], 0) + 1
    new_dups = {ch for ch, codes in inv.items() if len(codes) > 1}
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    duplicate_chars = {
        ch: inv[ch] for ch in summary["duplicate_chars"] if ch in new_dups
    }
    # 新たに二重でなくなった文字（ぶ）も除外済み。新規重複は無し想定だが念のため取込まない。
    summary["summary"]["distinct_chars"] = len(inv)
    summary["summary"]["duplicate_chars"] = len(duplicate_chars)
    summary["summary"]["tiers"] = dict(sorted(tiers.items()))
    summary["duplicate_chars"] = duplicate_chars
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(
        f"summary: distinct={len(inv)} duplicates={len(duplicate_chars)} tiers={dict(sorted(tiers.items()))}"
    )


if __name__ == "__main__":
    main()

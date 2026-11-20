"""全角ラテン文字グリフの対応表修正。

OCRベースの自動同定では、フォントの全角英字グリフ（例: ４ＷＤ）の一部が
字形の似た仮名・漢字へ誤割当てされていた。実グリフのビットマップを直接読み、
さらに連続コードが ROM/RPG/GAME/180 等の実在語を綴ることで裏付けて確定した修正。

確定根拠:
  - ビットマップ直読（tools 内の Font.glyph、ASCII アート目視）
  - 連続コードの綴り: 067B 0693 06A7 = "ROM", 067B 0694 06A2 = "RPG",
                       06A2 0678 06A7 0690 = "GAME"
  - 出現頻度: 06A5 は 845 回＝高頻度の常用字（'メ'）であり全角Ｘではない。
              06DC は ')' 形状で出現 5 回（旧 'Ｘ' は OCR の誤読）。

このフォントの全角ラテン集合は最終的に:
  数字 0-9、大文字 A B C D E F G H I J K L M O P R S T U V W、小文字 e l v。
  （N Q X Y Z はフォント未収録）
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

CHARMAP_DIR = Path(__file__).resolve().parent.parent / "out" / "gfx" / "font" / "charmap"

# code(int) -> 正しい文字。誤割当てを実グリフ直読で確定したもの。
FIXES = {
    0x0679: "Ｈ",  # 旧 '"'  : 明確に H
    0x067C: "Ｔ",  # 旧 'の' : 明確に T
    0x06A0: "Ｃ",  # 旧 'Ｏ' : 明確に C（Ｏ は 0x0693 が保持）
    0x06A3: "Ｊ",  # 旧 'ひ' : 明確に J
    0x06A6: "Ｉ",  # 旧 'こ' : 明確に I（セリフ付き）
    0x06C4: "Ｕ",  # 旧 'U'  : 半角→全角へ正規化
    0x06DC: "）",  # 旧 'Ｘ' : 実際は右丸括弧。Ｘ はフォント未収録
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
    #    既存の代表が有効ならそのまま、無効/不在なら最小コードを採用。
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
    # 元ファイルのキー順（漢字→…）を可能な限り保つ: 旧キー順→新規キーを末尾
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
    # 元の順序を保ったまま、二重でなくなった文字を除去し、コード列を更新
    duplicate_chars = {
        ch: inv[ch] for ch in summary["duplicate_chars"] if ch in new_dups
    }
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

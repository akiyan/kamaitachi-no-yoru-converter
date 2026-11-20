"""Apply manually-verified charmap corrections to charmap_by_code.json.

Each correction was confirmed by rendering the actual ROM glyph (see the scenario
text where the OCR mis-identified visually-similar kanji). Re-runnable and
idempotent: it only rewrites entries whose current value still matches `old`.
A log of applied corrections is kept in manual_corrections.json for provenance.
"""
from __future__ import annotations

import json
from pathlib import Path

CHARMAP = Path(__file__).resolve().parent.parent / "out/gfx/font/charmap/charmap_by_code.json"
LOG = CHARMAP.parent / "manual_corrections.json"

# code -> (old_ocr, correct, note)
CORRECTIONS = {
    0x000D: ("間", "聞", "聞こえる/聞き返した（門+耳）"),
    0x001F: ("関", "閑", "閑古鳥（門+木）"),
    0x0020: ("間", "関", "関係/玄関（門+关）"),
    0x0157: ("稼", "移", "目移り（禾+多）"),
    0x01C4: ("取", "敢", "果敢かつ（攵）"),
    0x027F: ("謗", "誇", "誇らしい（言+夸）"),
    0x0349: ("労", "劣", "負けず劣らず（少+力）"),
    0x06E7: ("力", "カ", "カメラ/カット（片仮名カ、片仮名ブロック内）"),
    0x06F6: ("葛", "暮", "日が暮れ（艹+大+日）"),
    0x0703: ("は", "ォ", "フォーカス/フォーク/フォロー（小書き片仮名ォ）"),
    0x0736: ("す", "オ", "オート/ラジオ/オーナー/オジサン（片仮名オ）"),
    0x0192: ("横", "械", "機械/機械音（木+戒、ROMグリフ確認）"),
    0x01CB: ("後", "緩", "米ソの緊張が緩んだ（糸+爰、ROMグリフ確認）"),
    0x0271: ("繋", "緊", "米ソの緊張（糸+臤、ROMグリフ確認）"),
    0x0395: ("棚", "細", "細いピアノ線（糸+田、ROMグリフ確認）"),
    0x03FF: ("夜", "枝", "もみの木の枝（木+支、ROMグリフ確認）"),
    0x04CB: ("後", "針", "針と糸（金+十、ROMグリフ確認）"),
    0x0727: ("工", "エ", "エキスパート（片仮名ブロック内、ROMグリフ確認）"),
    # 濁点カタカナ列 ビ063D ブ063E プ063F _0640 ボ0641。平仮名べは0x06CEに別途あり
    0x0640: ("べ", "ベ", "カタカナ・ベ（濁点カタカナ列の位置・字形で確認）"),
    # 句読点グリフ（制御コード 0x1058-0x1061 が $9F3F/$01:AC11 で展開する実描画先）
    0x06E0: ("・", "。", "句点グリフ（制御0x1058の展開先）"),
    0x06DF: ("・", "、", "読点グリフ（制御0x105Bの展開先）"),
    0x06E2: ("?", "？", "全角疑問符グリフ（制御0x105Dの展開先）"),
    0x06F0: ("」", "』", "二重閉じ括弧グリフ（制御0x105Aの展開先）"),
    0x0743: (":", "：", "全角コロン（例 １８：５５。半角:と誤同定）"),
}


def main():
    cm = json.loads(CHARMAP.read_text())
    log = json.loads(LOG.read_text()) if LOG.exists() else {}
    applied, skipped = [], []
    for code, (old, new, note) in sorted(CORRECTIONS.items()):
        key = "0x%04X" % code
        cur = cm.get(key)
        if cur == new:
            skipped.append((key, "already %s" % new))
            continue
        if cur != old:
            skipped.append((key, "current=%r != expected old=%r; not touching" % (cur, old)))
            continue
        cm[key] = new
        log[key] = {"old": old, "new": new, "note": note}
        applied.append((key, "%s -> %s" % (old, new)))
    CHARMAP.write_text(json.dumps(cm, ensure_ascii=False, indent=0))
    LOG.write_text(json.dumps(log, ensure_ascii=False, indent=1))
    print("applied:", applied)
    print("skipped:", skipped)


if __name__ == "__main__":
    main()

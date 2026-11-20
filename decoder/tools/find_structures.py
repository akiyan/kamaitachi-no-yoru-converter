"""かまいたち ROM 内の主要構造を、弟切草の形式をテンプレに静的検出する。

検出対象:
 1. フォント幅ビットマスク表 (8000,C000,E000,...,FFFE,FFFF) -> フォント描画ルーチン近傍
 2. LDA #$1F 等のフォント本体バンク定数
 3. フォントメタデータ表 (5byte構造: RR / WR / off_lo off_hi / 0H0)
 4. Huffman 木 (隣接する左右2配列, 葉=MSB1, 内部=index)
 5. 開始点ポインタ (3byte * 3)
"""
from __future__ import annotations
import struct
from romlib import load_rom, file_to_lorom, lorom_to_file, rd16

rom = load_rom()
N = len(rom)

def hexdump(off, length=32):
    return " ".join(f"{b:02X}" for b in rom[off:off+length])

# --- 1. 幅ビットマスク表: FFFF<<(16-w) for w=1..16 = 8000,C000,...,FFFF -------
def find_width_bitmask_table():
    masks = bytes()
    for w in range(1, 17):
        m = (0xFFFF << (16 - w)) & 0xFFFF
        masks += struct.pack("<H", m)  # little endian (LDA absolute,x)
    # 弟切草では $00A5F1 付近。まず厳密一致を探す。
    hits = []
    start = 0
    while True:
        i = rom.find(masks, start)
        if i < 0:
            break
        hits.append(i)
        start = i + 1
    # 最初の数語だけの緩い一致も探す (末尾が違うかもしれない)
    partial = masks[:16]  # 8000..FF00 の8語
    phits = []
    start = 0
    while True:
        i = rom.find(partial, start)
        if i < 0:
            break
        phits.append(i)
        start = i + 1
    return hits, phits

# --- 3. フォントメタデータ表検出 ---------------------------------------------
# 1構造 = 5byte: [R_lo][W:4|R_hi:4][off_lo][off_hi][0 0 H H H H 0 0]
# 条件: byte4 & 0xC3 == 0, offset(LE of byte2,3) 単調増加, 連続多数
def find_font_metadata():
    best = []
    i = 0x4000  # コード/テーブル域
    while i < 0x20000 - 5*8:
        # この位置から5byte構造が何個連続するか
        cnt = 0
        off_prev = -1
        j = i
        ok = True
        while j + 5 <= 0x20000:
            b4 = rom[j+4]
            offv = rom[j+2] | (rom[j+3] << 8)
            w = rom[j+1] >> 4
            if (b4 & 0xC3) != 0:
                break
            if w == 0 or w > 16:
                break
            if offv < off_prev:
                break
            off_prev = offv
            cnt += 1
            j += 5
        if cnt >= 20:
            best.append((i, cnt))
        i += 1
    return best

# --- 4. Huffman 木検出 --------------------------------------------------------
# 隣接2配列 right[], left[] (各 ENTRIES 個, 2byte LE)。
# 葉ノード: value & 0x8000 != 0。内部ノード: value < ENTRIES (次index)。
# root = 最終 entry。全 entry が「葉 or 有効index」を満たす連続領域を探す。
def find_huffman_trees():
    # 各オフセットで「value<0x8000 のものは全て < (推定entries)」となる最大連続長を測る
    # まず弟切草近傍 0x10000-0x18000 を重点的に。
    results = []
    region_start, region_end = 0x10000, 0x18000
    off = region_start
    while off < region_end:
        # この off から、内部ノード値の最大値+1 を entries 候補として連続性を確認
        vals = []
        j = off
        maxinner = 0
        while j + 2 <= N:
            v = rom[j] | (rom[j+1] << 8)
            vals.append(v)
            if not (v & 0x8000):
                if v > maxinner:
                    maxinner = v
            j += 2
            if len(vals) > 0x800:
                break
        # entries 推定: 内部ノード値はインデックスなので entries> maxinner
        # 連続して「葉 or v<=len」を満たす長さ
        # ここでは単純に、最初の K 個で葉率がだいたい半分かを見るスクリーニング
        leaf = sum(1 for v in vals[:0x600] if v & 0x8000)
        results.append((off, leaf, maxinner))
        off += 2
        if off > region_start + 0x4000:
            break
    return results

if __name__ == "__main__":
    print("=== 1. width bitmask table (8000..FFFF) ===")
    hits, phits = find_width_bitmask_table()
    print("full(16-word) hits:", [hex(h) for h in hits], "->",
          [f"${file_to_lorom(h)>>16:02X}:{file_to_lorom(h)&0xFFFF:04X}" for h in hits])
    print("partial(8-word) hits:", [hex(h) for h in phits])

    print("\n=== 3. font metadata table candidates (>=20 structs) ===")
    fm = find_font_metadata()
    # 重複を間引き: 連続offsetの塊の代表だけ
    for off, cnt in fm[:20]:
        print(f"  file {off:#07x} (${file_to_lorom(off)>>16:02X}:{file_to_lorom(off)&0xFFFF:04X}) "
              f"structs={cnt}  first5={hexdump(off,5)}")

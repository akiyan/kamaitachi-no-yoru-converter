"""Huffman 木 (隣接する右/左2配列) を被覆条件で厳密検出する。

完全二分木 (内部ノード E 個, 葉 E+1 個) を
  right[0..E-1], left[0..E-1] (各2byte LE, 隣接) で表す。
不変条件: 内部ノード(MSB0)の値 v は その entry の通し位置 k より小さい。
被覆条件: right/left 合わせた内部 entry の集合 = ちょうど {0,1,...,E-2} (root以外の全内部)。
          → 内部 entry 数 = E-1, 葉 entry 数 = E+1, max内部値 = E-2。
"""
from __future__ import annotations
from romlib import load_rom, file_to_lorom

rom = load_rom()
N = len(rom)

def scan(region_start, region_end, emin=0x300, emax=0x1800):
    cands = []
    base = region_start
    while base < min(region_end, N-2):
        # entry[0] は葉でなければ即スキップ
        v0 = rom[base] | (rom[base+1] << 8)
        if not (v0 & 0x8000):
            base += 1
            continue
        inner_count = 0
        inner_set_size = 0
        seen = set()
        k = 0
        j = base
        ok = True
        inner_max = -1
        # 偶数 k = 2E のたびに被覆判定
        while j + 2 <= N and k < emax * 2 + 4:
            v = rom[j] | (rom[j+1] << 8)
            if v & 0x8000:
                pass
            else:
                if v >= k:          # 単調不変条件違反 → この base は不可
                    break
                if v in seen:       # 内部ノードは子として一意のはず
                    pass
                seen.add(v)
                inner_count += 1
                if v > inner_max:
                    inner_max = v
            k += 1
            j += 2
            # 全葉(グラフィック)領域は内部ノードが出ないので早期打ち切り
            if k == 0x40 and inner_count == 0:
                break
            if k % 2 == 0:
                E = k // 2
                if E >= emin:
                    # 被覆: 内部数==E-1, 集合=={0..E-2}
                    if inner_count == E - 1 and len(seen) == E - 1 and inner_max == E - 2:
                        cands.append((base, E))
        base += 1
    return cands

if __name__ == "__main__":
    import sys
    lo = int(sys.argv[1], 0) if len(sys.argv) > 1 else 0x0
    hi = int(sys.argv[2], 0) if len(sys.argv) > 2 else 0x300000
    print(f"=== 厳密 Huffman 木検出 (被覆条件) in {lo:#x}-{hi:#x} ===")
    found = scan(lo, hi, emin=0x100)
    for base, E in found:
        lb = base + 2*E
        a = file_to_lorom(base); la = file_to_lorom(lb)
        nchars = E + 1
        print(f"  right@{base:#08x}(${a>>16:02X}:{a&0xFFFF:04X})  E={E:#x}  "
              f"left@{lb:#08x}(${la>>16:02X}:{la&0xFFFF:04X})  chars={nchars:#x}({nchars})")
    if not found:
        print("  なし")

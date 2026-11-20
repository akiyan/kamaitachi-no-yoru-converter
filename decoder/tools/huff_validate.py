"""(right_base, ENTRIES) を仮定し Huffman 木の完全性を検証して正しい構成を確定する。

木は ENTRIES 個の内部ノードを持つ。entry[i] は right[]/left[] それぞれ 2byte LE。
left_base = right_base + 2*ENTRIES (隣接)。root = index ENTRIES-1。
完全な木の条件:
  - root から辿ると全内部ノード index が「子」として丁度1回ずつ出現 (root以外)
  - 葉は ENTRIES+1 個
  - index は範囲内、無限ループ無し
"""
from __future__ import annotations
import sys
from romlib import load_rom, file_to_lorom

rom = load_rom()

def get(base, i):
    o = base + 2*i
    return rom[o] | (rom[o+1] << 8)

def validate(right_base, entries):
    left_base = right_base + 2*entries
    root = entries - 1
    seen_internal = set()
    leaves = []
    stack = [root]
    ok = True
    reason = ""
    while stack:
        idx = stack.pop()
        if idx in seen_internal:
            ok = False; reason = f"internal {idx:#x} visited twice"; break
        if not (0 <= idx < entries):
            ok = False; reason = f"index {idx:#x} out of range"; break
        seen_internal.add(idx)
        for base in (right_base, left_base):
            v = get(base, idx)
            if v & 0x8000:
                leaves.append(v & 0x7FFF)
            else:
                stack.append(v)
        if len(seen_internal) > entries:
            ok = False; reason = "too many internal"; break
    if ok:
        if len(seen_internal) != entries:
            ok = False; reason = f"reached {len(seen_internal):#x}/{entries:#x} internal"
        elif len(leaves) != entries + 1:
            ok = False; reason = f"leaves {len(leaves):#x} != entries+1 {entries+1:#x}"
    return ok, reason, leaves

if __name__ == "__main__":
    right_base = int(sys.argv[1], 0) if len(sys.argv) > 1 else 0x14316
    print(f"right_base = {right_base:#x} (${file_to_lorom(right_base)>>16:02X}:{file_to_lorom(right_base)&0xFFFF:04X})")
    found = []
    for entries in range(0x300, 0x900):
        ok, reason, leaves = validate(right_base, entries)
        if ok:
            found.append((entries, leaves))
            lb = right_base + 2*entries
            print(f"  ✓ ENTRIES={entries:#x}  left_base={lb:#x} "
                  f"(${file_to_lorom(lb)>>16:02X}:{file_to_lorom(lb)&0xFFFF:04X})  "
                  f"chars={len(leaves):#x}")
    if not found:
        # 近傍の base もずらして探索
        print("  完全一致なし。base を -8..+8 ずらして再探索:")
        for db in range(-8, 9):
            rb = right_base + db
            for entries in range(0x300, 0x900):
                ok, _, leaves = validate(rb, entries)
                if ok:
                    print(f"    ✓ base={rb:#x} ENTRIES={entries:#x} chars={len(leaves):#x}")

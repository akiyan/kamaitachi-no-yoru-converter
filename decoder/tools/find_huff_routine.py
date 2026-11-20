"""Huffman木読みルーチンを命令パターンで特定し、左右テーブルのアドレスを逆引きする。

着眼: 木探索は
   LDX <index>
   LDA right_tree,X   ; BD ll hh   (16bit, abs,X)
   ... bit=0なら
   LDA left_tree,X    ; BD ll hh
   BPL/BMI で 葉(MSB1)判定
左右テーブルは隣接 (left = right + 2*E)。
banks 0-2 (file 0..0x18000) を走査して BD 命令のオペランドを集め、
「2つの BD オペランドが近接命令内に現れ、その指す先がもっともらしい木」かを検査する。
"""
from __future__ import annotations
from romlib import load_rom, file_to_lorom, lorom_to_file
from huff_validate import validate  # (right_base_file, entries)->(ok,reason,leaves)

rom = load_rom()
N = len(rom)

def scan_BD_pairs(lo, hi, window=24):
    """近接する2つの BD 命令を列挙。(off1, op1, off2, op2)"""
    bd_positions = []
    for i in range(lo, hi):
        if rom[i] == 0xBD:  # LDA abs,X
            op = rom[i+1] | (rom[i+2] << 8)
            bd_positions.append((i, op))
    pairs = []
    for a in range(len(bd_positions)):
        off1, op1 = bd_positions[a]
        for b in range(a+1, len(bd_positions)):
            off2, op2 = bd_positions[b]
            if off2 - off1 > window:
                break
            pairs.append((off1, op1, off2, op2))
    return pairs

def try_tree(op_low_a, op_low_b, banks=range(0x00, 0x10)):
    """2つの16bitオペランド(=テーブルのlow16)について、隣接木として妥当か全バンクで検査。"""
    results = []
    diff = abs(op_low_a - op_low_b)
    # 隣接なら diff = 2*E。E候補。
    if diff < 0x200 or diff % 2 != 0:
        return results
    E = diff // 2
    right_low = min(op_low_a, op_low_b)
    for bank in banks:
        if right_low < 0x8000:
            continue
        try:
            rb = lorom_to_file((bank << 16) | right_low)
        except Exception:
            continue
        if rb + 4*E > N:
            continue
        ok, reason, leaves = validate(rb, E)
        if ok:
            results.append((bank, rb, E, leaves))
    return results

if __name__ == "__main__":
    pairs = scan_BD_pairs(0x0000, 0x18000, window=24)
    print(f"近接BDペア数: {len(pairs)}")
    hits = []
    seen = set()
    for off1, op1, off2, op2 in pairs:
        key = (min(op1,op2), max(op1,op2))
        if key in seen:
            continue
        res = try_tree(op1, op2)
        for bank, rb, E, leaves in res:
            seen.add(key)
            a = file_to_lorom(rb)
            print(f"  ★木発見! code@{off1:#07x} ops={op1:#06x}/{op2:#06x} "
                  f"-> right@{rb:#08x}(${a>>16:02X}:{a&0xFFFF:04X}) E={E:#x} chars={len(leaves):#x}")
            hits.append((rb, E))
    if not hits:
        print("近接BDペアからは木未検出。op頻度上位を表示:")
        from collections import Counter
        c = Counter(op for _,op in scan_BD_pairs.__wrapped__(0x0,0x18000)) if False else None

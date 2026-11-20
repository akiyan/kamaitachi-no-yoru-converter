"""Build a scenario branch graph for Kamaitachi no Yoru and dump it as Markdown.

BFS from the opening start point, following JMP (0x100F), conditional JMP
(0x1010-0x1013) and CHOICE (0x1050-0x1057) edges. Each node is a script entry
position (file, bit); a node's segment is decoded linearly until it reaches a
branch point. Targets that decode to garbage (Huffman bit-misalignment) are
flagged -- see docs/scenario_engine.md (local bank-5 backward pointers are a
known open issue).
"""
from __future__ import annotations

import argparse
import json
from collections import deque
from pathlib import Path

from romlib import load_rom, lorom_to_file
import script_parser as sp
import scenario_render as sr

CM = json.load(open(Path(__file__).resolve().parent.parent /
                    "out/gfx/font/charmap/charmap_by_code.json"))
PUNC = {0x1058: "。", 0x1059: "」", 0x105A: "』", 0x105B: "、", 0x105C: "！",
        0x105D: "？", 0x1060: "「", 0x1061: "『"}
NAME = {0x101B: "【主人公】", 0x101C: "【ヒロイン】", 0x101D: "【名3】",
        0x101E: "【名4】", 0x101F: "【名5】"}
ANNOT = {
    0x1015: "palette blue(reuse)", 0x1016: "NOP", 0x1024: "ページ実行",
    0x1027: "BG遷移", 0x1028: "BG遷移引数", 0x1029: "BG遷移派生", 0x102A: "BG遷移bit8",
    0x102B: "GFX組load", 0x102C: "GFX組free", 0x102D: "GFX組load+100",
    0x102E: "GFX組free+100", 0x102F: "GFX組load+200", 0x1030: "GFX組free+200",
    0x1031: "GFX load", 0x1032: "GFX load+100", 0x1033: "GFX load+200",
    0x1034: "GFX free", 0x1035: "GFX free+100", 0x1036: "GFX free+200",
    0x1037: "overlay", 0x1040: "sound control", 0x1041: "sound play",
    0x1042: "sound stop", 0x1043: "sound fade-in", 0x1044: "sound fade-out+stop",
    0x1047: "sound control", 0x1048: "sound play(control)", 0x1049: "sound volume/pan+track",
    0x103C: "palette blue", 0x103D: "palette green", 0x103E: "palette red",
    0x103F: "palette morph",
}
JMP = 0x100F
COND_JMP = {0x1010, 0x1011, 0x1012, 0x1013}
CHOICE = set(range(0x1050, 0x1058))


def gly(c):
    return CM.get("0x%04X" % c, "□")


# ---- bigram readability model (trained on the opening main route) ----------
import math
from collections import Counter

_BG = Counter()
_UG = Counter()
_VOCAB = 0


def _train_bigram(rom):
    global _VOCAB
    ev, _ = sp.parse(rom, 0x05, 0xFE79, 7, max_tokens=15000)
    chars = [gly(c) for e in ev if e.kind == "text" for c in e.text_codes]
    for a, b in zip(chars, chars[1:]):
        _BG[(a, b)] += 1
        _UG[a] += 1
    if chars:
        _UG[chars[-1]] += 1
    _VOCAB = len(_UG)


def bigram_lp(chars):
    if len(chars) < 8:
        return 0.0  # too short to judge
    lp = 0.0
    for a, b in zip(chars, chars[1:]):
        lp += math.log((_BG[(a, b)] + 0.1) / (_UG[a] + 0.1 * _VOCAB))
    return lp / (len(chars) - 1)


SUSPECT_THRESHOLD = -5.5  # bigram_lp below this == likely Huffman misalignment


def label(lorom, bit):
    return "n_%02X%04X_%d" % (lorom >> 16, lorom & 0xFFFF, bit)


def addr_str(lorom, bit):
    return "$%02X:%04X.%d" % (lorom >> 16, lorom & 0xFFFF, bit)


def readable_score(rom, bank, addr, bit, n=70, bitbuf=None):
    """Bigram log-likelihood of the first n decoded glyphs (higher = cleaner)."""
    try:
        ev, _ = sp.parse(rom, bank, addr, bit, max_tokens=n + 8, bitbuf=bitbuf)
    except Exception:
        return -99.0
    chars = [gly(c) for e in ev if e.kind == "text" for c in e.text_codes][:n]
    return bigram_lp(chars)


def decode_segment(rom, bank, addr, bit, max_tokens=4000, bitbuf=None):
    """Decode one segment until a branch point. Returns (events, branch).
    With an explicit bitbuf (jump-target state), skip _init_bit_offset so addr
    is not advanced (the (addr, bitbuf) pair is already ready to read)."""
    r = sp.ScriptReader(rom, bank, addr, 0 if bitbuf is not None else bit)
    if bitbuf is not None:
        r.bitbuf = bitbuf
    events = []
    cur = []
    branch = None
    n = 0

    def flush():
        if cur:
            events.append(("text", list(cur)))
            cur.clear()

    while n < max_tokens:
        token, _ = r.read_token()
        n += 1
        if token < 0x1000:
            cur.append(token)
            continue
        idx = token & 0x0FFF
        b0, b1, b2, b3 = sp.arg_entry(rom, idx)
        if token == JMP:
            flush()
            p = r.read_pointer()
            branch = ("jmp", [p])
            break
        if token in COND_JMP:
            flush()
            v, _ = r.read_token()
            p = r.read_pointer()
            events.append(("cjmp", token, v, p))
            continue  # fall through
        if token in CHOICE or b0 in (0, 1):
            flush()
            N = (b1 & 3) + 2
            vals = [r.read_token()[0] for _ in range(N + 1)]
            ptrs = [r.read_pointer() for _ in range(N)]
            branch = ("choice", ptrs, vals, token)
            break
        # generic control: consume args, record
        vals = []
        ptrs = []
        cnt = b1 & 3
        for i in range(cnt):
            if (b1 >> (2 + i)) & 1:
                ptrs.append(r.read_pointer())
            else:
                vals.append(r.read_token()[0])
        flush()
        events.append(("ctrl", token, vals, ptrs))
    flush()
    return events, branch


def render_screens(events):
    """Render a node's segment events as readable text via the shared renderer:
    dialogue/paragraph line breaks (no wrapping), control codes as [NAME args]."""
    items = []
    for e in events:
        if e[0] == "text":
            items.append(("text", e[1]))
        elif e[0] == "ctrl":
            items.append(("ctrl", e[1], e[2], e[3]))
        elif e[0] == "cjmp":          # token, val, ptr -> [CJMP val $tgt]
            items.append(("ctrl", e[1], [e[2]], [e[3]]))
    return sr.render_stream(items)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bank", type=lambda x: int(x, 16), default=0x05)
    ap.add_argument("--addr", type=lambda x: int(x, 16), default=0xFE79)
    ap.add_argument("--bit", type=int, default=7)
    ap.add_argument("--max-nodes", type=int, default=120)
    ap.add_argument("--type", default="graph", help="ファイル名の種類部 scenario_<TS>_<種類>.md")
    ap.add_argument("--out-dir", default="../docs/scenario")
    args = ap.parse_args()

    rom = load_rom()
    _train_bigram(rom)
    root = (lorom_to_file((args.bank << 16) | args.addr), args.bit,
            (args.bank << 16) | args.addr)
    # node key = (file, bit); store lorom for display
    queue = deque()
    seen = {}
    order = []

    def lorom_of(bank, addr):
        return (bank << 16) | addr

    start_lorom = lorom_of(args.bank, args.addr)
    queue.append((args.bank, args.addr, args.bit, start_lorom, None))
    seen[(root[0], args.bit)] = "START"

    nodes = {}  # key -> dict
    edges = []  # (src_key, dst_key, kind, info)

    while queue and len(nodes) < args.max_nodes:
        bank, addr, bit, lorom, bitbuf = queue.popleft()
        key = (lorom_to_file(lorom), bit)
        events, branch = decode_segment(rom, bank, addr, bit, bitbuf=bitbuf)
        score = readable_score(rom, bank, addr, bit, bitbuf=bitbuf)
        nodes[key] = {
            "lorom": lorom, "bit": bit, "text": render_screens(events),
            "score": score, "branch": branch,
            "n_pages": sum(1 for e in events if e[0] == "ctrl" and e[1] == 0x1025),
        }
        order.append(key)

        def add_target(p, kind, info=""):
            tl = p.target_lorom
            tb = p.target_bit
            tkey = (p.target_file, tb)
            edges.append((key, tkey, kind, info, tl, tb))
            if tkey not in seen and len(seen) < args.max_nodes * 3:
                seen[tkey] = label(tl, tb)
                queue.append((tl >> 16, tl & 0xFFFF, tb, tl, p.target_bitbuf))

        # collect conditional jumps inside the segment
        for e in events:
            if e[0] == "cjmp":
                add_target(e[3], "cond", "flag=%d" % e[2])
        if branch:
            if branch[0] == "jmp":
                add_target(branch[1][0], "goto")
            elif branch[0] == "choice":
                for i, p in enumerate(branch[1]):
                    add_target(p, "choice", "opt%d" % i)

    # ---- write markdown ----
    from datetime import datetime as _dt
    lines = []
    lines.append("# かまいたちの夜 シナリオ分岐グラフ（暫定）\n")
    lines.append("> 自動生成: `tools/script_graph.py`。冒頭 `%s` からBFSで JMP/条件JMP/選択肢を辿った。\n"
                 % addr_str(start_lorom, args.bit))
    lines.append("> 改行はセリフ(「)・段落・場面(CLEAR=空行)で反映、折り返しなし。"
                 "本文以外の制御コードは全て名前付きで併記（確度が低いコードのみ `[Cxx]` の16進）。"
                 "SFX/音量/ポインタ等の引数は識別用に表示。全仕様は `docs/scenario_control_codes.md`。"
                 "グリフ0x0000は全角スペースで出力。各ノード見出しに「どの分岐から来たか」を付記。\n")
    lines.append("> ポインタは実ROMルーチン($9BBE/$9C18/$9A4A)を65816エミュで実行して解決済み。")
    lines.append("> ⚠ = 冒頭本文から学習した可読性スコアが低いQA候補。短文・英字・特殊ルートでも"
                 "低くなるため構造エラーを意味しない。全3 rootの正規IR検証は `docs/scenario_ir_v000.md`。\n")
    lines.append("> ChangeLog: %s — 種類 `%s`（フロー追従ポインタ解決・制御コード半角[]・改行整形・誤字補正反映）\n"
                 % (_dt.now().strftime("%Y-%m-%d %H:%M:%S"), args.type))
    n_choice = sum(1 for n in nodes.values() if n["branch"] and n["branch"][0] == "choice")
    n_jmp = sum(1 for n in nodes.values() if n["branch"] and n["branch"][0] == "jmp")
    n_cond = sum(1 for k, t, kd, *_ in edges if kd == "cond")
    n_bad = sum(1 for n in nodes.values() if n["score"] < SUSPECT_THRESHOLD)
    lines.append("## 統計\n")
    lines.append(f"- ノード数: {len(nodes)}（上限 {args.max_nodes}）")
    lines.append(f"- 選択肢ノード: {n_choice} / 無条件JMP終端: {n_jmp} / 条件JMP辺: {n_cond}")
    lines.append(f"- 疑わしいノード(可読性スコア<-5.5): {n_bad}\n")

    # mermaid (capped)
    lines.append("## グラフ図（mermaid, 先頭60辺）\n")
    lines.append("```mermaid")
    lines.append("graph TD")
    idmap = {k: "N%d" % i for i, k in enumerate(order)}
    for k in order:
        node = nodes[k]
        tag = "⚠" if node["score"] < SUSPECT_THRESHOLD else ""
        snippet = node["text"].replace("\n", " ").replace('"', "'")[:18]
        lines.append('  %s["%s%s<br/>%s"]' % (idmap[k], tag, addr_str(node["lorom"], node["bit"]), snippet))
    cnt = 0
    for src, dst, kind, info, tl, tb in edges:
        if cnt >= 60:
            break
        s = idmap.get(src)
        d = idmap.get(dst)
        if not s:
            continue
        if not d:
            d = "U_%02X%04X_%d" % (tl >> 16, tl & 0xFFFF, tb)
            lines.append('  %s(["%s ?"])' % (d, addr_str(tl, tb)))
        arrow = {"goto": "-->", "cond": "-. 条件 .->", "choice": "==>"}[kind]
        lab = ("|%s|" % info) if info else ""
        lines.append("  %s %s%s %s" % (s, arrow, lab, d))
        cnt += 1
    lines.append("```\n")

    # incoming-edge role per node (so a node is clearly "choice 1054's option 0", etc.)
    incoming = {}
    for src, dst, kind, info, tl, tb in edges:
        s_node = nodes.get(src)
        s_lbl = addr_str(s_node["lorom"], s_node["bit"]) if s_node else "?"
        role = {"goto": "JMP", "cond": "条件分岐", "choice": "選択肢"}.get(kind, kind)
        incoming.setdefault(dst, []).append("%s %s の %s" % (s_lbl, role, info))

    # per-node detail
    lines.append("## ノード詳細\n")
    for k in order:
        node = nodes[k]
        tag = " ⚠文字化け" if node["score"] < SUSPECT_THRESHOLD else ""
        lines.append("### %s%s\n" % (addr_str(node["lorom"], node["bit"]), tag))
        inc = incoming.get(k)
        if inc:
            lines.append("*流入元: %s*\n" % " ／ ".join(inc[:4]))
        out_edges = [(d, kd, info, tl, tb) for s, d, kd, info, tl, tb in edges if s == k]
        lines.append("```")
        lines.append(node["text"] if node["text"] else "(テキストなし)")
        lines.append("```")
        br = node["branch"]
        if br and br[0] == "choice":
            lines.append("**選択肢 (%s, %d択):**" % ("%04X" % br[3], len(br[1])))
            for i, p in enumerate(br[1]):
                bad = " ⚠" if nodes.get((p.target_file, p.target_bit), {}).get("score", 0) < SUSPECT_THRESHOLD else ""
                lines.append("- 選択%d → %s%s" % (i, addr_str(p.target_lorom, p.target_bit), bad))
        elif br and br[0] == "jmp":
            p = br[1][0]
            lines.append("**→ JMP %s**" % addr_str(p.target_lorom, p.target_bit))
        conds = [e for e in out_edges if e[1] == "cond"]
        if conds:
            lines.append("**条件JMP:** " + ", ".join("%s(%s)" % (addr_str(tl, tb), info) for d, kd, info, tl, tb in conds))
        lines.append("")

    from datetime import datetime
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    out_dir = (Path(__file__).resolve().parent / args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    outp = out_dir / f"scenario_{ts}_{args.type}.md"
    outp.write_text("\n".join(lines), encoding="utf-8")
    print("wrote", outp, "nodes=", len(nodes), "edges=", len(edges))


if __name__ == "__main__":
    main()

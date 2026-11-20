"""Full charmap recovery pipeline for Kamaitachi no Yoru.

Stages (run independently; OCR is cached so analysis can be re-run cheaply):
  decompress -> select segments (coverage) -> OCR (cached) -> vote -> align
  with partial map -> shape-verify -> emit charmap_full.json + report.

Subcommands:
  stream    Build & cache the full glyph-code stream + line structure.
  select    Choose OCR segments giving each glyph >=K coverage.
  ocr       OCR the selected segments with manga-ocr, caching results.
  analyze   Vote, iteratively realign, shape-verify, emit outputs.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from romlib import load_rom
from dump_huffman_tokens import HuffmanReader
from render_clean_script import ctrl_arg_count
from render_huffman_preview import Font

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out/gfx/font/charmap"
OUT.mkdir(parents=True, exist_ok=True)

LINE = 0x1000
CLEAR = 0x1025
START = (0x0E, 0x8000)


def build_stream(max_tokens=4_000_000):
    """Decompress the whole script into render-lines (lists of glyph codes)."""
    rom = load_rom()
    r = HuffmanReader(rom, *START)
    lines = [[]]
    toks = 0
    while toks < max_tokens:
        try:
            tok, _ = r.read_token()
        except Exception:
            break
        toks += 1
        if tok in (LINE, CLEAR):
            if lines[-1]:
                lines.append([])
            continue
        if tok >= 0x1000:
            for _ in range(ctrl_arg_count(rom, tok)):
                r.read_token(); toks += 1
            continue
        lines[-1].append(tok)
    if lines and not lines[-1]:
        lines.pop()
    return lines


def cmd_stream(args):
    lines = build_stream()
    (OUT / "stream.json").write_text(json.dumps(lines))
    freq = Counter()
    for ln in lines:
        freq.update(ln)
    (OUT / "freq.json").write_text(json.dumps(
        {f"0x{k:04X}": v for k, v in sorted(freq.items())}, ensure_ascii=False))
    print(f"lines={len(lines)} chars={sum(len(l) for l in lines)} "
          f"distinct={len(freq)}")


def chunk(codes, size):
    for i in range(0, len(codes), size):
        yield codes[i:i + size]


def cmd_select(args):
    lines = json.loads((OUT / "stream.json").read_text())
    K, size, cap = args.k, args.chunk, args.cap
    segs = []
    for ln in lines:
        segs.extend(chunk(ln, size))
    cov = Counter()
    chosen = []
    # First pass: document order, pick segments that still help reach K.
    for s in segs:
        if any(cov[c] < K for c in s):
            chosen.append(s)
            cov.update(s)
        if len(chosen) >= cap:
            break
    freq = Counter()
    for ln in lines:
        freq.update(ln)
    reachable = [c for c in freq if cov[c] >= min(K, freq[c])]
    (OUT / "segments.json").write_text(json.dumps(chosen))
    print(f"segments chosen={len(chosen)} (cap {cap}); "
          f"codes reaching min(K,freq)={len(reachable)}/{len(freq)}")


def _cache_path(backend):
    return OUT / f"ocr_{backend}.json"


def _load_segments(args):
    segs = json.loads((OUT / "segments.json").read_text())
    only = getattr(args, "only_codes", None)
    if only:
        want = set(json.loads(Path(only).read_text()))
        segs = [s for s in segs if any(c in want for c in s)]
    return segs


def cmd_ocr(args):
    import os
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    if args.backend == "mocr":
        import torch
        torch.set_num_threads(1)
        from charmap_ocr import ocr_mangaocr as ocr_fn
    else:
        from charmap_ocr import ocr_image as ocr_fn
    from charmap_ocr import render_line
    rom = load_rom(); font = Font(rom)
    segs = _load_segments(args)
    if args.shards > 1:
        segs = [s for i, s in enumerate(segs) if i % args.shards == args.shard]
    cp = (OUT / f"ocr_{args.backend}_shard{args.shard}of{args.shards}.json"
          if args.shards > 1 else _cache_path(args.backend))
    cache = json.loads(cp.read_text()) if cp.exists() else {}
    todo = [s for s in segs if _key(s) not in cache]
    print(f"[{args.backend} shard {args.shard}/{args.shards}] "
          f"to OCR: {len(todo)}/{len(segs)} (cached {len(cache)})", flush=True)
    for i, s in enumerate(todo):
        cache[_key(s)] = ocr_fn(render_line(font, s, scale=args.scale))
        if (i + 1) % 100 == 0:
            cp.write_text(json.dumps(cache, ensure_ascii=False))
            print(f"  [{args.backend} {args.shard}] {i+1}/{len(todo)}", flush=True)
    cp.write_text(json.dumps(cache, ensure_ascii=False))
    print(f"[{args.backend} {args.shard}] done; cache {len(cache)}")


def cmd_ocrb(args):
    """Batched manga-ocr in a single process using all CPU threads."""
    import torch
    from manga_ocr.ocr import MangaOcr, post_process
    from charmap_ocr import render_line
    m = MangaOcr()
    rom = load_rom(); font = Font(rom)
    segs = _load_segments(args)
    cp = _cache_path("mocr")
    cache = json.loads(cp.read_text()) if cp.exists() else {}
    todo = [s for s in segs if _key(s) not in cache]
    B = args.batch
    print(f"[mocr-batch] to OCR {len(todo)}/{len(segs)} (cached {len(cache)}) "
          f"batch={B}", flush=True)
    done = 0
    with torch.no_grad():
        for i in range(0, len(todo), B):
            batch = todo[i:i + B]
            imgs = [render_line(font, s, scale=args.scale).convert("L").convert("RGB")
                    for s in batch]
            px = torch.stack([m._preprocess(im) for im in imgs]).to(m.model.device)
            out = m.model.generate(px, max_length=64)
            for s, o in zip(batch, out):
                txt = post_process(m.tokenizer.decode(o.cpu(), skip_special_tokens=True))
                cache[_key(s)] = txt
            done += len(batch)
            if (i // B) % 5 == 0:
                cp.write_text(json.dumps(cache, ensure_ascii=False))
                print(f"  [mocr-batch] {done}/{len(todo)}", flush=True)
    cp.write_text(json.dumps(cache, ensure_ascii=False))
    print(f"[mocr-batch] done; cache {len(cache)}")


def cmd_merge(args):
    for backend in ("tess", "mocr"):
        cp = _cache_path(backend)
        merged = json.loads(cp.read_text()) if cp.exists() else {}
        shards = sorted(OUT.glob(f"ocr_{backend}_shard*.json"))
        for f in shards:
            merged.update(json.loads(f.read_text()))
        if merged:
            cp.write_text(json.dumps(merged, ensure_ascii=False))
            print(f"{backend}: merged {len(merged)} entries "
                  f"({len(shards)} shards) -> {cp}")


def _key(codes):
    return ",".join(map(str, codes))


def _collect_votes(segs, cache, rounds, table_anchor=None):
    """Positional votes from one OCR cache, with iterative realignment."""
    import difflib
    votes = defaultdict(Counter)
    pairs = []
    for s in segs:
        txt = "".join(ch for ch in cache.get(_key(s), "") if not ch.isspace())
        pairs.append((s, txt))
        if txt and len(txt) == len(s):
            for c, ch in zip(s, txt):
                votes[c][ch] += 1

    def tbl_now():
        return {c: cnt.most_common(1)[0][0] for c, cnt in votes.items()}

    for _ in range(rounds):
        tbl = tbl_now()
        if table_anchor:
            tbl = {**table_anchor, **tbl}
        for s, txt in pairs:
            if not txt or len(txt) == len(s):
                continue
            ref = "".join(tbl.get(c, "￿") for c in s)
            sm = difflib.SequenceMatcher(a=ref, b=txt, autojunk=False)
            for tag, i1, i2, j1, j2 in sm.get_opcodes():
                if tag == "equal" or (i2 - i1) != (j2 - j1):
                    continue
                for k in range(i2 - i1):
                    votes[s[i1 + k]][txt[j1 + k]] += 1
    return votes


def cmd_analyze(args):
    from shape_verify import normalize, glyph_bitmap, similarity, verify_code
    rom = load_rom(); font = Font(rom)
    segs = json.loads((OUT / "segments.json").read_text())
    extra = OUT / "nonscript_segments.json"
    if extra.exists():
        segs = segs + json.loads(extra.read_text())
    freq = {int(k, 16): v for k, v in
            json.loads((OUT / "freq.json").read_text()).items()}

    tess = json.loads(_cache_path("tess").read_text()) if _cache_path("tess").exists() else {}
    mocr = json.loads(_cache_path("mocr").read_text()) if _cache_path("mocr").exists() else {}
    print(f"caches: tess={len(tess)} mocr={len(mocr)}")

    v_tess = _collect_votes(segs, tess, args.rounds) if tess else defaultdict(Counter)
    # anchor mocr realignment with tess majority to help long lines
    anchor = {c: cnt.most_common(1)[0][0] for c, cnt in v_tess.items()}
    v_mocr = _collect_votes(segs, mocr, args.rounds, anchor) if mocr else defaultdict(Counter)

    _normcache = {}
    def gnorm(c):
        if c not in _normcache:
            _normcache[c] = normalize(glyph_bitmap(font, c))
        return _normcache[c]

    def candidates(c):
        """Ranked plausible candidates as list of (char, ev, sim, score)."""
        mv = {k: v for k, v in v_mocr.get(c, {}).items() if len(k) == 1}
        tv = {k: v for k, v in v_tess.get(c, {}).items() if len(k) == 1}
        cands = set(mv) | set(tv)
        if not cands:
            return []
        rn = gnorm(c)
        mtop = max(mv.values()) if mv else 0
        plaus = {ch for ch in cands
                 if mv.get(ch, 0) >= max(2, 0.15 * mtop) or tv.get(ch, 0) >= 3
                 or (mv.get(ch, 0) >= 1 and similarity(rn, ch) >= 0.6)}
        if not plaus:
            plaus = cands
        out = []
        for ch in plaus:
            sim = similarity(rn, ch)
            ev = args.wmocr * mv.get(ch, 0) + tv.get(ch, 0)
            out.append((ch, ev, sim, ev * (max(sim, 0.01) ** args.alpha)))
        out.sort(key=lambda t: -t[3])
        return out

    cand_map = {c: candidates(c) for c in range(1, font.num_chars + 1)}

    def pick(c, taken_blocked):
        for ch, ev, sim, sc in cand_map[c]:
            if ch in taken_blocked:
                continue
            tot = sum(t[1] for t in cand_map[c]) or 1
            return ch, ev, ev / tot, sim
        return (None, 0, 0, 0.0)

    table = {}
    choice = {}
    for c in range(1, font.num_chars + 1):
        choice[c] = pick(c, set())
        if choice[c][0]:
            table[c] = choice[c][0]

    # Look-alike / duplicate resolution: when several SCRIPT glyphs claim the
    # same char, the best-shape glyph keeps it; a loser switches to its best
    # alternative candidate **iff** shape prefers that alternative (so genuine
    # size-variant duplicates, where shape fits both, are left intact).
    for _ in range(3):
        owners = defaultdict(list)
        for c, (ch, ev, conf, sim) in choice.items():
            if ch and freq.get(c, 0) > 0:
                owners[ch].append(c)
        changed = 0
        for ch, codes in owners.items():
            if len(codes) < 2:
                continue
            codes.sort(key=lambda c: -choice[c][3])  # by shape sim, best first
            for loser in codes[1:]:
                alts = [t for t in cand_map[loser] if t[0] != ch]
                if alts and alts[0][2] > choice[loser][3] + 0.02:
                    ch2, ev2, sim2, _ = alts[0]
                    tot = sum(t[1] for t in cand_map[loser]) or 1
                    choice[loser] = (ch2, ev2, ev2 / tot, sim2)
                    table[loser] = ch2
                    changed += 1
        if not changed:
            break

    report = []
    for c in range(1, font.num_chars + 1):
        ch, ev, conf, sim = choice[c]
        report.append((c, ch, ev, conf, sim, freq.get(c, 0),
                       dict(v_mocr.get(c, {})), dict(v_tess.get(c, {}))))

    pool = set()
    for cnt in list(v_mocr.values()) + list(v_tess.values()):
        pool.update(cnt)
    pool.update(_base_charset())   # so non-script glyphs can shape-match too
    _shape_rescue(font, report, table, pool, args)
    _emit(font, table, report, freq)


def _base_charset():
    """Standard JP characters for shape-matching glyphs absent from the script."""
    chars = set()
    # hiragana + katakana (incl. small/voiced) and prolonged mark
    for cp in range(0x3041, 0x3097):
        chars.add(chr(cp))
    for cp in range(0x30A1, 0x30FB):
        chars.add(chr(cp))
    chars.update("ー、。「」『』・！？（）【】〜…：；／")
    chars.update("０１２３４５６７８９")
    chars.update("ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺ")
    # common kanji: rely on OCR pool; add joyo set if available via a file later.
    return chars


def _shape_rescue(font, report, table, pool, args):
    from shape_verify import normalize, glyph_bitmap, similarity
    pool = [p for p in pool if len(p) == 1]
    rescued = 0
    new_report = []
    for row in report:
        c, ch, ev, conf, sim, fr, mv, tv = row
        if ch is None:
            rn = normalize(glyph_bitmap(font, c))
            best, bs = None, 0.0
            for cand in pool:
                sc = similarity(rn, cand)
                if sc > bs:
                    bs, best = sc, cand
            if best and bs >= args.shape_thr:
                table[c] = best
                new_report.append((c, best, 0, 0.0, bs, fr, mv, tv, "shape"))
                rescued += 1
                continue
        new_report.append((c, ch, ev, conf, sim, fr, mv, tv, "ocr" if ch else ""))
    report[:] = new_report
    print(f"shape-rescued {rescued} previously-unmapped glyphs")


def _emit(font, table, report, freq):
    # Lossless, authoritative: one entry per glyph code.
    by_code = {f"0x{c:04X}": ch for c, ch in sorted(table.items())}
    (OUT / "charmap_by_code.json").write_text(
        json.dumps(by_code, ensure_ascii=False, indent=1))

    # Requested {char: code} form. Duplicates (same char, multiple codes) keep
    # the highest-evidence code; all collisions are listed in the report.
    ev_by_code = {r[0]: r[2] for r in report}
    char_to_codes = defaultdict(list)
    for c, ch in table.items():
        char_to_codes[ch].append(c)
    char_keyed = {}
    duplicates = {}
    for ch, codes in char_to_codes.items():
        codes_sorted = sorted(codes, key=lambda c: -ev_by_code.get(c, 0))
        char_keyed[ch] = f"0x{codes_sorted[0]:04X}"
        if len(codes) > 1:
            duplicates[ch] = [f"0x{c:04X}" for c in sorted(codes)]
    (OUT / "kamaitachi_charmap_full.json").write_text(
        json.dumps(char_keyed, ensure_ascii=False, indent=1))

    def tier(ch, ev, sim, fr, method):
        if not ch:
            return "none"
        if method == "shape":
            return "shape-only"
        if fr == 0:
            return "nonscript-low"      # single-glyph OCR, treat as tentative
        if ev >= 18 and sim >= 0.55:
            return "high"
        if ev >= 6 and sim >= 0.45:
            return "med"
        return "low"

    unidentified = [f"0x{r[0]:04X}" for r in report if not r[1]]
    tiers = Counter()
    import csv as _csv
    with (OUT / "coverage_report.csv").open("w", newline="") as fh:
        w = _csv.writer(fh)
        w.writerow(["code", "char", "tier", "method", "evidence",
                    "confidence", "shape_sim", "freq", "mocr_votes", "tess_votes"])
        for (c, ch, ev, conf, sim, fr, mv, tv, method) in report:
            t = tier(ch, ev, sim, fr, method)
            tiers[t] += 1
            mvs = "|".join(f"{k}:{v}" for k, v in sorted(mv.items(), key=lambda x: -x[1]))
            tvs = "|".join(f"{k}:{v}" for k, v in sorted(tv.items(), key=lambda x: -x[1]))
            w.writerow([f"0x{c:04X}", ch or "", t, method, f"{ev:.1f}",
                        f"{conf:.3f}", f"{sim:.3f}", fr, mvs, tvs])

    summary = {
        "total_glyphs": len(report),
        "mapped": sum(1 for r in report if r[1]),
        "unidentified": len(unidentified),
        "distinct_chars": len(char_keyed),
        "duplicate_chars": len(duplicates),
        "in_script_glyphs": sum(1 for r in report if r[5] > 0),
        "tiers": dict(tiers),
    }
    (OUT / "charmap_summary.json").write_text(json.dumps(
        {"summary": summary, "unidentified_codes": unidentified,
         "duplicate_chars": duplicates}, ensure_ascii=False, indent=1))
    print(f"emitted: {summary}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("stream").set_defaults(func=cmd_stream)
    p = sub.add_parser("select"); p.set_defaults(func=cmd_select)
    p.add_argument("--k", type=int, default=7)
    p.add_argument("--chunk", type=int, default=10)
    p.add_argument("--cap", type=int, default=12000)
    p = sub.add_parser("ocr"); p.set_defaults(func=cmd_ocr)
    p.add_argument("--backend", choices=["tess", "mocr"], default="tess")
    p.add_argument("--scale", type=int, default=6)
    p.add_argument("--shard", type=int, default=0)
    p.add_argument("--shards", type=int, default=1)
    p.add_argument("--only-codes", default=None)
    p = sub.add_parser("ocrb"); p.set_defaults(func=cmd_ocrb)
    p.add_argument("--scale", type=int, default=6)
    p.add_argument("--batch", type=int, default=16)
    p.add_argument("--only-codes", default=None)
    sub.add_parser("merge").set_defaults(func=cmd_merge)
    p = sub.add_parser("analyze"); p.set_defaults(func=cmd_analyze)
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--wmocr", type=float, default=6.0)
    p.add_argument("--alpha", type=float, default=2.0)
    p.add_argument("--shape-thr", type=float, default=0.62)
    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()

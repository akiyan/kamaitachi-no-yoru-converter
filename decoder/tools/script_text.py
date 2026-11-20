"""Render Kamaitachi no Yoru scenario (main route, linear) as readable Markdown.

Uses the shared renderer (scenario_render): dialogue/paragraph line breaks (no
fixed-width wrapping), control codes as half-width [NAME arg arg] tokens with
their arguments (sound ids/volumes, pointer targets), CLEAR = scene break.
Output goes to docs/scenario/ with a timestamped, ChangeLog-style filename.

See docs/scenario_engine.md / scenario_control_codes.md for code semantics.
"""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

from romlib import load_rom
import script_parser as sp
import scenario_render as sr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bank", type=lambda x: int(x, 16), default=0x05)
    ap.add_argument("--addr", type=lambda x: int(x, 16), default=0xFE79)
    ap.add_argument("--bit", type=int, default=7)
    ap.add_argument("-n", "--max-tokens", type=int, default=60000)
    ap.add_argument("--choice", type=int, default=0, help="選択肢で辿る選択番号(既定0)")
    ap.add_argument("--type", default="main_route", help="ファイル名の種類部 scenario_<TS>_<種類>.md")
    ap.add_argument("--out-dir", default="../docs/scenario")
    args = ap.parse_args()

    rom = load_rom()
    events, warn = sp.parse_flow(rom, args.bank, args.addr, args.bit,
                                 max_tokens=args.max_tokens, choice=args.choice)
    body = sr.render_stream(sr.events_to_items(events))

    n_choice = sum(1 for e in events if e.kind == "ctrl" and 0x1050 <= e.token <= 0x1057)
    n_scene = sum(1 for e in events if e.kind == "ctrl" and e.token == 0x1025)
    n_chars = sum(len(e.text_codes) for e in events if e.kind == "text")
    ts = datetime.now().strftime("%Y%m%d%H%M%S")

    head = [
        "# かまいたちの夜 シナリオ本文（メインルート・制御フロー追従）\n",
        "> 自動生成: `tools/script_text.py`。起点 `$%02X:%04X` bit%d から実際の制御フローを辿って"
        "デコード（JMPは飛び先へ追従、選択肢は選択%d、条件JMPはフォールスルー）。\n"
        % (args.bank, args.addr, args.bit, args.choice),
        "> 改行はセリフ(「)・段落・場面(CLEAR=空行)で反映、折り返しなし。\n",
        "> 本文以外の制御コードは全て名前付きで本文中に併記（例 `[SOUND_PLAY 00C7]` `[BGTRANS 000A 007A]` `[CJMP …]`）。\n"
        "> 名前は実コード逆アセンブルで確定した機能名。確度が低い（未確定の）コードのみ `[Cxx]` の16進表示。\n"
        "> 音源ID/音量/ポインタ等の引数は識別用にそのまま表示。同期音は `[SOUND_PLAY_SYNC]`、非同期音は `[SOUND_PLAY]`。"
        "`LIFE=END@秒`は自然停止、`LIFE=SUSTAINED>=30s`は30秒以上持続。\n"
        "> 全コード仕様・確度は `docs/scenario_control_codes.md`。グリフ0x0000は全角スペースで出力。\n",
        "> 名前変数は主人公=透、ヒロイン=真理として出力。charmap の誤同定は随時補正"
        "（`tools/fix_charmap_typos.py`、ISSUES #4）。\n",
        "> ChangeLog: %s — 種類 `%s`（フロー追従・制御コード半角[]・改行整形・誤字補正反映）\n"
        % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), args.type),
        "\n**統計**: 本文%d字 / 場面%d / 選択肢%d（%dトークン分）\n"
        % (n_chars, n_scene, n_choice, args.max_tokens),
        "\n---\n",
    ]
    out_dir = (Path(__file__).resolve().parent / args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    outp = out_dir / f"scenario_{ts}_{args.type}.md"
    outp.write_text("\n".join(head) + "\n" + body + "\n", encoding="utf-8")
    print("wrote", outp, "chars=", n_chars, "scenes=", n_scene, "choices=", n_choice)


if __name__ == "__main__":
    main()

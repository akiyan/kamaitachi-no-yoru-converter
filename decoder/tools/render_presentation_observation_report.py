"""Render the static/runtime presentation-command specification as Markdown."""
from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "docs" / "scenario" / "disasm" / "presentation_commands_v000.json"
RUNTIME = ROOT / "docs" / "scenario" / "disasm" / "presentation_observations_v000.json"
OUT = ROOT / "docs" / "scenario_presentation_runtime_v000.md"


def main() -> None:
    static = json.loads(STATIC.read_text(encoding="utf-8"))["presentation_commands"]
    runtime = json.loads(RUNTIME.read_text(encoding="utf-8"))["commands"]
    lines = [
        "# Picture-effect 83コマンド 実行観測仕様 v000",
        "",
        "> 静的逆アセンブル `presentation_commands_v000.json` と、MesenCE上の実ROM実行",
        "> `presentation_observations_v000.json` を統合した移植・命名仕様。",
        "",
        "## 1. 結論",
        "",
        "`$103A` のpicture-effect ID `$00–$52` は **83/83すべて実ハンドラ到達済み**。",
        "ROMを書き換えず、手動操作もせず、実シナリオ背景・実scheduler・実PPU状態で各IDを",
        "120 frameずつ観測した。全83件にhandler、実行時間、画面差分、WRAM/VRAM/CGRAM/OAM差分、",
        "PPU shadow時系列があるため、移植ABIと再現試験の入力は揃っている。",
        "",
        "重要な実測訂正は `$22`。旧静的名の `0→15` は逆で、実際は **INIDISP 15→0を",
        "44 frameで行う高速暗転**。`$45` も15→0だが、各輝度を8 tick保持する低速暗転である。",
        "",
        "## 2. 実行方法",
        "",
        "1. Lua自動入力でタイトルからnew gameへ進み、実背景とscenario schedulerを初期化。",
        "2. frame 9694の自然なpresentation `$45` 起動時、worker `$03:BB08` の",
        "   `LDA $1C84`直前でmailbox IDだけを対象IDへ置換。",
        "3. handler実行callbackで83/83の到達を確認し、各120 frameをPNGとCSVへ記録。",
        "4. 前後のWRAM/VRAM/CGRAM/OAMを保存し、画面hash・平均輝度・PPU shadowを集約。",
        "",
        "ROM byte、scheduler、stack、背景、palette、handler codeは変更していない。",
        "生データは `out/presentation_lab/runs_v021/`（git管理外）にある。",
        "",
        "## 3. 全83コマンド",
        "",
        "`active`はmailbox bit15が立っていた観測frame数。別workerを起動してmailboxを先に",
        "完了するコマンドもあるため、短い値は『画面効果なし』を意味しない。`frames`はeffect",
        "active window内の異なる画面数。",
        "",
        "| ID | 確定名 | handler | scenario使用 | active | frames | WRAM/VRAM/CGRAM/OAM差分byte | active中PPU変化 |",
        "|---:|---|---|---:|---:|---:|---|---|",
    ]
    for command, observed in zip(static, runtime, strict=True):
        memory = observed["memory_changed_bytes"]
        memory_text = "/".join(str(memory[key]) for key in ("wram", "vram", "cgram", "oam"))
        registers = ", ".join(observed["changed_register_runs"]) or "—"
        lines.append(
            f"| `{command['id']}` | `{command['name']}` | `{command['handler']}` | "
            f"{command['reachable_use_count']} | {observed['active_frame_count']} | "
            f"{observed['image_metrics']['distinct_frames']} | {memory_text} | {registers} |"
        )
    lines.extend([
        "",
        "## 4. 画面から確定した主な演出族",
        "",
        "- 幾何遷移: `$05`縦圧縮、`$07`走査線shutter、`$0C`円形iris、`$18/$2E`縦slit、",
        "  `$1C`横slit、`$1E`4枚羽根iris、`$2F`水平線collapse。",
        "- dissolve／wipe: `$1A`random pixel dissolve、`$1D`赤noise dissolve、",
        "  `$3A`赤diagonal wipe。",
        "- palette／輝度: `$12`gold silhouette、`$15/$16/$23`whiteout、`$22/$45`暗転、",
        "  `$28`cyan flash、`$3C`white→cyan、`$3D`white→luma。",
        "- UI: `$41/$46/$52` profile/start menu、`$42/$43` resume/chapter menu、",
        "  `$44` bookmark削除確認。",
        "- animation: `$4B` sparkle＋「終」glyph animation。",
        "",
        "## 5. 解釈上の制約",
        "",
        "単一の初期化済み背景を共通baselineにしたため、事前upload済み素材や外部cancelを要求する",
        "loopは、画面不変でも内部処理がないとは限らない。`$38/$4E/$50/$51`などは静的CFG・",
        "buffer差分・calleeを正本とし、今回の画面名を無理に付けていない。逆に幾何遷移、輝度、",
        "menu文言のようにbaselineに依存せず識別できるものだけruntime名へ昇格した。",
        "",
        "## 6. 再生成",
        "",
        "```sh",
        ".venv/bin/python tools/run_presentation_lab.py 0x00-0x52 \\",
        "  --output out/presentation_lab/runs_v021 --post-frames 120 --timeout 60 --jobs 4",
        ".venv/bin/python tools/analyze_presentation_observations.py",
        ".venv/bin/python tools/analyze_presentation_commands.py",
        ".venv/bin/python tools/render_presentation_observation_report.py",
        "```",
        "",
    ])
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    main()

"""Render low-readability scenario IR nodes as a compact QA report."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
IR = ROOT / "docs" / "scenario" / "scenario_ir_v000.json"
OUT = ROOT / "docs" / "scenario_ir_qa_v000.md"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ir", type=Path, default=IR)
    parser.add_argument("--output", type=Path, default=OUT)
    args = parser.parse_args()
    data = json.loads(args.ir.read_text(encoding="utf-8"))
    incoming = Counter(edge["to"] for edge in data["edges"])
    suspect = sorted(
        (node for node in data["nodes"] if node["qa"]["suspect_readability"]),
        key=lambda node: node["qa"]["readability_score"],
    )
    lines = [
        "# シナリオIR可読性QA v000", "",
        "`scenario_ir_v000.json`の構造validatorとは別に、冒頭本文から学習したbigramスコアが"
        "低いノードを抽出した。23件を本文として確認した結果、全件で文頭から日本語または意図された"
        "英字表示が連続しており、旧課題にあった『先頭だけbitずれ後に自己再同期』は再現しなかった。", "",
        "低スコアの主因は短文、`GAME OVER`等の英字、コメディ/ゲームブック系の語彙、charmap誤認だった。"
        "ROMグリフ確認により`針/細/緊/緩/械/枝/エ`の7件を補正済み。", "",
        "|node|score|glyphs|incoming|本文冒頭|", "|---|---:|---:|---:|---|",
    ]
    for node in suspect:
        text = "".join(event.get("text", "") for event in node["events"]
                       if event["op"] == "text")
        snippet = text[:72].replace("|", "\\|").replace("\n", " ")
        lines.append(
            f"|`{node['id']}`|{node['qa']['readability_score']:.3f}|"
            f"{node['qa']['text_glyph_count']}|{incoming[node['id']]}|{snippet}|"
        )
    lines.extend(["", "## 判定", "",
                  "23件は構造上の失敗から除外しない。IRでは`qa.suspect_readability=true`を保持し、"
                  "今後の固有名詞・特殊記号charmap確認候補として扱う。分岐target、bitbuf、token境界は"
                  "validatorで独立に整合済みである。", ""])
    args.output.write_text("\n".join(lines), encoding="utf-8")
    print(args.output)
    print(f"suspect nodes={len(suspect)}")


if __name__ == "__main__":
    main()

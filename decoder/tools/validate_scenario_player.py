#!/usr/bin/env python3
"""Validate the standalone file:// scenario player and copied ROM assets."""
from __future__ import annotations

import json
import math
from pathlib import Path
import wave

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "out/scenario_player_v000"


def all_active_routes_reach_end(data: dict) -> tuple[bool, int]:
    ends = set(data["endNodes"])
    terminal_paths = 0

    def walk(node_id: str, path: tuple[str, ...]) -> bool:
        nonlocal terminal_paths
        if node_id in path or node_id not in data["nodes"]:
            return False
        if node_id in ends:
            terminal_paths += 1
            return True
        options = data["choices"].get(node_id, {}).get("options", {}).values()
        targets = [row["target"] for row in options if not row["disabled"]]
        if not targets:
            successor = data["flow"].get(node_id)
            return successor is not None and walk(successor, path + (node_id,))
        return all(walk(target, path + (node_id,)) for target in targets)

    return walk(data["startNode"], ()), terminal_paths


def punctuation_prepass_paths_are_balanced(data: dict) -> tuple[bool, int]:
    """Run the disassembled $04/$06 prepass state across every active route."""
    ends = set(data["endNodes"])
    terminal_paths = 0

    def walk(node_id: str, quote_flags: int, suppressed: bool) -> bool:
        nonlocal terminal_paths
        for event in data["nodes"][node_id]["events"]:
            if event.get("op") != "control":
                continue
            token = event["token"]
            if token in (0x1002, 0x1003):
                suppressed = True
            if not 0x1058 <= token <= 0x1061:
                continue
            if token == 0x1059:
                quote_flags &= ~0x01
            elif token == 0x105A:
                quote_flags &= ~0x02
            elif token == 0x1060:
                quote_flags |= 0x01
            elif token == 0x1061:
                quote_flags |= 0x02
            if token not in (0x105E, 0x105F):
                suppressed = False

        if node_id in ends:
            terminal_paths += 1
            return quote_flags == 0 and not suppressed
        options = data["choices"].get(node_id, {}).get("options", {}).values()
        targets = [row["target"] for row in options if not row["disabled"]]
        if targets:
            return all(walk(target, quote_flags, suppressed) for target in targets)
        return walk(data["flow"][node_id], quote_flags, suppressed)

    return walk(data["startNode"], 0, False), terminal_paths


def main() -> None:
    errors: list[str] = []
    required = ["index.html", "styles.css", "app.js", "scenario_player_data_v000.json",
                "player_manifest_v000.json"]
    for name in required:
        if not (OUTPUT / name).is_file():
            errors.append(f"missing {name}")

    index = (OUTPUT / "index.html").read_text(encoding="utf-8")
    styles = (OUTPUT / "styles.css").read_text(encoding="utf-8")
    app = (OUTPUT / "app.js").read_text(encoding="utf-8")
    source = (ROOT / "player/src/main.js").read_text(encoding="utf-8")
    data = json.loads((OUTPUT / "scenario_player_data_v000.json").read_text(encoding="utf-8"))
    routes_valid, terminal_path_count = all_active_routes_reach_end(data)
    punctuation_paths_valid, punctuation_path_count = punctuation_prepass_paths_are_balanced(data)
    immediate_punctuation_page_ends = sum(
        1
        for node in data["nodes"].values()
        for current, following in zip(node["events"], node["events"][1:])
        if current.get("op") == "control"
        and 0x1058 <= current.get("token", 0) <= 0x105D
        and following.get("op") == "control"
        and following.get("token") == 0x1025
    )
    explicit_input_branch = source.split("token === 0x100d) {", 1)[1].split("} else if", 1)[0]
    explicit_newline_branch = source.split("token === 0x100e) {", 1)[1].split("} else if", 1)[0]
    checks = {
        "classic_script_bundle": '<script src="app.js"></script>' in index and "type=\"module\"" not in index,
        "no_external_cdn": "https://" not in index and "http://" not in index,
        "no_runtime_fetch": "fetch(" not in app,
        "data_embedded_in_bundle": "kamaitachi-scenario-scan-player-data" in app,
        "images_embedded_for_file_protocol": all(
            row.get("dataUri", "").startswith("data:image/png;base64,")
            for kind in ("backgrounds", "silhouettes")
            for row in data["assets"][kind].values()
        ) and "data:image/png;base64," in app,
        "punctuation_prepass_matches_disassembly": all(fragment in source for fragment in (
            "punctuationPrepassSuppressed", "quoteFlags", "token === 0x1002 || token === 0x1003",
            "if (token === 0x1059) this.quoteFlags &= ~0x01",
            "if (token === 0x105a) this.quoteFlags &= ~0x02",
            "if (token === 0x1060) this.quoteFlags |= 0x01",
            "if (token === 0x1061) this.quoteFlags |= 0x02",
            "token !== 0x105e && token !== 0x105f",
        )),
        "synthetic_100d_wait_rules": all(fragment in source for fragment in (
            "if (token === 0x1058)",
            "[0x1059, 0x105c, 0x105d].includes(token)",
            "token === 0x105a && this.quoteFlags === 0",
            "$100D synthesized by",
        )),
        "explicit_100e_is_newline_only": (
            'inputWait = "input"' in explicit_input_branch
            and "this.appendNewline();" in explicit_newline_branch
            and "inputWait" not in explicit_newline_branch
        ),
        "punctuation_lookahead_heuristics_removed": all(fragment not in source for fragment in (
            "punctuationDelay", "nextBoundaryIsPageClear", "closingQuoteWaitMode",
            "resolvePendingLineBreak", "quoteStack", "inQuote",
        )),
        "punctuation_state_balanced_on_all_30_routes": (
            punctuation_paths_valid and punctuation_path_count == 30
        ),
        "punctuation_prepass_state_is_visible": (
            'id="state-punct"' in index
            and 'id="state-punct-detail"' in index
            and "$04=${this.punctuationPrepassSuppressed" in source
            and 'synthesized.push("$1001($0000)")' in source
        ),
        "immediate_page_clear_uses_one_input": (
            immediate_punctuation_page_ends == 72
            and 'if (inputWait === "input")' in source
            and 'nextEvent.token === 0x1025' in source
            and 'inputWait = "page";' in source
        ),
        "background_uses_contain_layout": "Math.min" in app and "object-fit: contain" in styles,
        "pageexec_text_is_suppressed": all(fragment in source for fragment in (
            "token === 0x1024", "suppressTextUntilClear = true", "TEXT SKIP / $1024→$1025",
            "token === 0x1025 && this.suppressTextUntilClear",
        )),
        "syncwait_uses_rom_units": all(fragment in source for fragment in (
            "await this.syncDelay(values[0] || 0)", "const frames = rawUnits * 10",
            "SYNC / $1000",
        )),
        "bgtrans_clears_silhouettes": "this.stage.clearGfx()" in source and "this.state.gfx = []" in source,
        "bgtrans_commits_preloaded_silhouettes": all(fragment in source for fragment in (
            "token === 0x1028 || token === 0x102a", "this.state.pendingGfx = []",
            "const nextGfx = this.state.pendingGfx || []",
            "nextGfx.forEach((gfxId) => this.loadGfx(gfxId))",
        )),
        "same_sustained_sequence_is_not_restarted": all(fragment in source for fragment in (
            "findActiveSequence(row.sequenceId)", "if (continuing) return continuing",
            "activeRow?.sequenceId === sequenceId",
        )),
        "start_node_exact": data["startNode"] == "n_05_fe6c_0054",
        "convergence_node_exact": data["convergenceNode"] == "n_06_84c8_0001",
        "restaurant_end_nodes_exact": set(data["endNodes"]) == {
            "n_06_8e38_08ce", "n_08_ac08_b50f"
        },
        "all_30_active_routes_reach_restaurant": routes_valid and terminal_path_count == 30,
        "terminal_choices_stop_before_next_scene": all(fragment in source for fragment in (
            "PLAYER_DATA.endNodes.includes(this.nodeId)",
            "if (PLAYER_DATA.endNodes.includes(this.nodeId)) return this.finish();",
        )),
        "primary_choice_targets_exact": {
            row["target"] for row in data["choices"]["n_06_81e4_005b"]["options"].values()
        } == {"n_06_84a2_14e5", "n_08_a51a_04e5"},
        "room_scope_exit_disabled": data["choices"]["n_08_a51a_04e5"]["options"]["1"]["disabled"],
        "lounge_route_converges": (
            data["choices"]["n_06_81e4_005b"]["options"]["0"]["target"]
            == "n_06_84a2_14e5"
            and data["flow"]["n_06_84a2_14e5"] == data["convergenceNode"]
        ),
        "room_route_converges": (
            data["choices"]["n_06_81e4_005b"]["options"]["1"]["target"]
            == "n_08_a51a_04e5"
            and data["choices"]["n_08_a51a_04e5"]["options"]["0"]["target"]
            == "n_08_a736_003a"
            and data["flow"]["n_08_a736_003a"] == data["convergenceNode"]
        ),
        "convergence_continues_to_lounge_conversation": (
            data["flow"][data["convergenceNode"]] == "n_06_8506_0003"
        ),
        "lounge_choice_targets_exact": {
            row["target"] for row in data["choices"]["n_06_8506_0003"]["options"].values()
        } == {"n_06_8724_0034", "n_08_a7fc_0001", "n_08_ff08_000c"},
        "restaurant_choice_targets_exact": {
            row["target"] for row in data["choices"]["n_06_8974_1655"]["options"].values()
        } == {"n_06_8d76_000c", "n_08_ab38_0117"},
    }
    decoded_text = "".join(
        event.get("text", "") for node in data["nodes"].values() for event in node["events"]
    )
    checks["scope_text_present"] = all(fragment in decoded_text for fragment in (
        "ようやく覚えたボーゲン",
        "ペンションに帰り着く頃には",
        "玄関脇の談話室で落ち合った",
        "夕食までどちらかの部屋で話でもしよう",
        "談話室へと降りた",
        "夕食が始まるまでの間そこに座って待つ",
        "どの子が好みなの",
        "食事の用意ができましたので食堂の方へどうぞ",
        "食堂のテーブルにはすでにナイフやフォークがセットされていた",
        "ぼくらも二人掛けのテーブルにつく",
    ))
    for name, valid in checks.items():
        if not valid:
            errors.append(name)

    asset_counts = {}
    for kind, rows in data["assets"].items():
        count = 0
        for row in rows.values():
            path = OUTPUT / row["path"]
            if not path.is_file():
                errors.append(f"missing {kind} asset: {path}")
                continue
            if path.resolve().is_relative_to(OUTPUT.resolve()) is False:
                errors.append(f"asset escapes package: {path}")
            if kind == "backgrounds":
                with Image.open(path) as image:
                    if image.size != (256, 224):
                        errors.append(f"unexpected background size: {path}: {image.size}")
            elif kind == "silhouettes":
                with Image.open(path) as image:
                    if image.size != (256, 256) or image.mode != "RGBA":
                        errors.append(f"unexpected OAM image: {path}: {image.size}/{image.mode}")
            elif kind == "audio":
                with wave.open(str(path), "rb") as stream:
                    if stream.getnchannels() != 2 or stream.getframerate() != 44100:
                        errors.append(f"unexpected audio format: {path}")
                    if row["playbackClass"] == "sustained":
                        loop = row.get("loop")
                        duration = stream.getnframes() / stream.getframerate()
                        if not loop or loop["mode"] not in {"sequence_period_crossfaded", "crossfaded_capture"}:
                            errors.append(f"missing loop metadata: {path}")
                        elif not math.isclose(loop["endSeconds"], duration, abs_tol=0.002):
                            errors.append(f"loop duration mismatch: {path}")
            count += 1
        asset_counts[kind] = count

    report = {
        "format": "kamaitachi-scenario-player-validation",
        "version": 0,
        "valid": not errors,
        "checks": checks,
        "counts": {
            "nodes": len(data["nodes"]),
            "events": data["totalEvents"],
            **asset_counts,
            "bundle_bytes": (OUTPUT / "app.js").stat().st_size,
        },
        "errors": errors,
    }
    path = OUTPUT / "player_validation_v000.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

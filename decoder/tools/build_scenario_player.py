#!/usr/bin/env python3
"""Build the file://-compatible HTML scenario scan player package."""
from __future__ import annotations

import argparse
from array import array
import base64
import json
from pathlib import Path
import shutil
import subprocess
import sys
import wave


ROOT = Path(__file__).resolve().parents[1]
PLAYER = ROOT / "player"
GENERATED = PLAYER / ".generated"
OUTPUT = ROOT / "out/scenario_player_v000"

NODE_ORDER = [
    "n_05_fe6c_0054",
    "n_05_ff2c_03f4",
    "n_06_8112_000c",
    "n_06_81e4_005b",
    "n_06_84a2_14e5",
    "n_08_a51a_04e5",
    "n_08_a736_003a",
    "n_06_84c8_0001",
    "n_06_8506_0003",
    "n_06_8724_0034",
    "n_06_8774_01e5",
    "n_08_a7fc_0001",
    "n_08_ff08_000c",
    "n_08_ff5a_0034",
    "n_08_ff9a_02f4",
    "n_08_ffdc_0002",
    "n_09_801c_0004",
    "n_06_8974_1655",
    "n_06_8d76_000c",
    "n_08_ab38_0117",
    "n_08_ab7c_0662",
    "n_06_8e38_08ce",
    "n_08_ac08_b50f",
]

CONVERGENCE_NODE = "n_06_84c8_0001"
END_NODES = ["n_06_8e38_08ce", "n_08_ac08_b50f"]

FLOW = {
    "n_05_fe6c_0054": "n_05_ff2c_03f4",
    "n_05_ff2c_03f4": "n_06_8112_000c",
    "n_06_8112_000c": "n_06_81e4_005b",
    "n_06_84a2_14e5": "n_06_84c8_0001",
    "n_08_a51a_04e5": "n_08_a736_003a",
    "n_08_a736_003a": "n_06_84c8_0001",
    "n_06_84c8_0001": "n_06_8506_0003",
    "n_06_8724_0034": "n_06_8774_01e5",
    "n_06_8774_01e5": "n_06_8974_1655",
    "n_08_a7fc_0001": "n_06_8974_1655",
    "n_08_ff5a_0034": "n_09_801c_0004",
    "n_08_ff9a_02f4": "n_09_801c_0004",
    "n_08_ffdc_0002": "n_06_8774_01e5",
    "n_09_801c_0004": "n_06_8774_01e5",
    "n_06_8d76_000c": "n_06_8e38_08ce",
    "n_08_ab7c_0662": "n_06_8e38_08ce",
}

CHOICES = {
    "n_06_81e4_005b": {
        "options": {
            "0": {
                "label": "談話室で待つ",
                "target": "n_06_84a2_14e5",
                "route": "lounge",
                "disabled": False,
                "note": "BG $09 / target $06:84A2.4",
            },
            "1": {
                "label": "どちらかの部屋で話す",
                "target": "n_08_a51a_04e5",
                "route": "room",
                "disabled": False,
                "note": "BG $28 / target $08:A51A.6",
            },
        }
    },
    "n_08_a51a_04e5": {
        "options": {
            "0": {
                "label": "もういいよ",
                "target": "n_08_a736_003a",
                "route": "room-return",
                "disabled": False,
                "note": "指定範囲内で談話室へ戻り、$06:84C8へ収束",
            },
            "1": {
                "label": "もうちょっと",
                "target": "n_0b_ee44_0006",
                "route": "extended-route",
                "disabled": True,
                "note": "長編の別展開へ進むため、このv000デモでは範囲外",
            },
        }
    },
    "n_06_8506_0003": {
        "options": {
            "0": {
                "label": "そんなつもりじゃない",
                "target": "n_06_8724_0034",
                "route": "lounge-talk",
                "disabled": False,
                "note": "三人組を見ていたことを否定 / target $06:8724.1",
            },
            "1": {
                "label": "ぼくの好みは君だけ",
                "target": "n_08_a7fc_0001",
                "route": "lounge-talk",
                "disabled": False,
                "note": "お調子者の返答 / target $08:A7FC.7",
            },
            "2": {
                "label": "じっくり吟味する",
                "target": "n_08_ff08_000c",
                "route": "lounge-talk",
                "disabled": False,
                "note": "三人から選ぶ追加分岐 / target $08:FF08.3",
            },
        }
    },
    "n_08_ff08_000c": {
        "options": {
            "0": {
                "label": "髪の長い子",
                "target": "n_08_ff5a_0034",
                "route": "lounge-talk",
                "disabled": False,
                "note": "target $08:FF5A.1",
            },
            "1": {
                "label": "太めの子",
                "target": "n_08_ff9a_02f4",
                "route": "lounge-talk",
                "disabled": False,
                "note": "target $08:FF9A.3",
            },
            "2": {
                "label": "眼鏡の子",
                "target": "n_08_ffdc_0002",
                "route": "lounge-talk",
                "disabled": False,
                "note": "target $08:FFDC.5",
            },
        }
    },
    "n_06_8974_1655": {
        "options": {
            "0": {
                "label": "……うん",
                "target": "n_06_8d76_000c",
                "route": "dinner",
                "disabled": False,
                "note": "香山夫人がきれいだと認める / target $06:8D76.3",
            },
            "1": {
                "label": "真理の方がずっときれい",
                "target": "n_08_ab38_0117",
                "route": "dinner",
                "disabled": False,
                "note": "target $08:AB38.4",
            },
        }
    },
    "n_08_ab38_0117": {
        "options": {
            "0": {
                "label": "お世辞なんかじゃない",
                "target": "n_08_ac08_b50f",
                "route": "dinner",
                "disabled": False,
                "note": "二人掛けテーブルの着席場面へ / target $08:AC08.6",
            },
            "1": {
                "label": "笑ってごまかす",
                "target": "n_08_ab7c_0662",
                "route": "dinner",
                "disabled": False,
                "note": "通常の着席場面へ / target $08:AB7C.1",
            },
        }
    },
}

VISIBLE_CONTROLS = {
    0x101B: "透",
    0x101C: "真理",
    0x101D: "【名3】",
    0x101E: "【名4】",
    0x101F: "【名5】",
}

BG_TOKENS = {0x1027, 0x1029}
GFX_LOAD_TOKENS = {0x102B, 0x102D, 0x102F, 0x1031, 0x1032, 0x1033}
AUDIO_ID_TOKENS = {0x1041, 0x1042, 0x1043, 0x1044, 0x1045}


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def values(event: dict) -> list[int]:
    return [arg["value"] for arg in event.get("arguments", []) if arg["type"] == "value"]


def normalize_argument(argument: dict) -> dict:
    if argument["type"] == "value":
        return {"type": "value", "value": argument["value"]}
    target = argument.get("resolved") or argument.get("target") or argument
    ready = target.get("target_ready_cursor") or target.get("ready_cursor") or {}
    return {
        "type": "pointer",
        "targetNode": target.get("target_node_id"),
        "targetCursor": ready.get("lorom") or target.get("target_lorom"),
        "packedRaw24": target.get("packed_raw_24"),
        "packedBit": target.get("packed_bit"),
    }


def normalize_event(event: dict) -> dict:
    row = {
        "op": event["op"],
        "sourceCursor": event.get("source_ready_cursor", {}).get("lorom"),
    }
    if "token" in event:
        row.update({
            "token": event["token"],
            "name": event.get("name"),
            "category": event.get("category"),
        })
    if event["op"] == "text":
        row["text"] = event["text"]
        row["glyphCount"] = len(event["glyph_codes"])
    elif event["op"] == "control":
        row["arguments"] = [normalize_argument(arg) for arg in event.get("arguments", [])]
        row["argumentDescriptor"] = event.get("argument_descriptor")
    elif event["op"] == "choice":
        row["variant"] = event["variant"]
        row["headerValues"] = event["header_values"]
        row["options"] = [{
            "optionIndex": option["option_index"],
            "targetNode": option["target"]["target_node_id"],
            "targetCursor": option["target"]["target_ready_cursor"]["lorom"],
            "packedRaw24": option["target"]["packed_raw_24"],
            "packedBit": option["target"]["packed_bit"],
        } for option in event["options"]]
    elif event["op"] == "jump":
        row["targetNode"] = event["target"]["target_node_id"]
        row["targetCursor"] = event["target"]["target_ready_cursor"]["lorom"]
    elif event["op"] == "conditional_jump":
        row["conditionValue"] = event["condition_value"]
        row["trueTargetNode"] = event["true_target"]["target_node_id"]
        row["trueTargetCursor"] = event["true_target"]["target_ready_cursor"]["lorom"]
        row["falsePath"] = event["false_path"]
    return row


def collect_resource_ids(nodes: list[dict]) -> tuple[set[int], set[int], set[int]]:
    backgrounds: set[int] = set()
    silhouettes: set[int] = set()
    audio: set[int] = set()
    for node in nodes:
        for event in node["events"]:
            if event["op"] != "control":
                continue
            vals = values(event)
            if not vals:
                continue
            token = event["token"]
            if token in BG_TOKENS:
                backgrounds.add(vals[-1])
            elif token in GFX_LOAD_TOKENS:
                if token in {0x1032, 0x102D}:
                    page = 0x100
                elif token in {0x1033, 0x102F}:
                    page = 0x200
                else:
                    page = 0
                silhouettes.add(vals[-1] + page)
            elif token in AUDIO_ID_TOKENS:
                audio.add(vals[-1])
    return backgrounds, silhouettes, audio


def copy_backgrounds(ids: set[int], manifest: dict, output: Path) -> dict:
    by_id = {row["gfx_id"]: row for row in manifest["resources"]}
    target = output / "assets/backgrounds"
    target.mkdir(parents=True, exist_ok=True)
    result = {}
    for gfx_id in sorted(ids):
        variant = by_id[gfx_id]["variants"][0]
        source = next(Path(path) for path in variant["output"] if path.endswith(".png"))
        destination = target / f"bg_{gfx_id:02X}.png"
        source_path = ROOT / source if not source.is_absolute() else source
        shutil.copy2(source_path, destination)
        result[str(gfx_id)] = {
            "id": gfx_id,
            "path": f"assets/backgrounds/{destination.name}",
            "source": str(source),
            "dataUri": "data:image/png;base64," + base64.b64encode(source_path.read_bytes()).decode("ascii"),
            "paletteRows": variant["used_palette_rows"],
        }
    return result


def copy_silhouettes(ids: set[int], manifest: dict, output: Path) -> dict:
    by_id = {row["control_input"]: row for row in manifest["sets"]}
    target = output / "assets/silhouettes"
    target.mkdir(parents=True, exist_ok=True)
    result = {}
    for control_id in sorted(ids):
        row = by_id.get(control_id)
        if not row or not row["frames"]:
            continue
        frame = row["frames"][0]
        source = Path(frame["output"])
        destination = target / f"silh_{control_id:03X}_frame_{frame['frame_id']:03X}.png"
        source_path = ROOT / source if not source.is_absolute() else source
        shutil.copy2(source_path, destination)
        result[str(control_id)] = {
            "id": control_id,
            "frameId": frame["frame_id"],
            "path": f"assets/silhouettes/{destination.name}",
            "source": str(source),
            "dataUri": "data:image/png;base64," + base64.b64encode(source_path.read_bytes()).decode("ascii"),
            "spriteCount": frame.get("sprite_count"),
        }
    return result


def copy_audio(ids: set[int], catalog: dict, output: Path) -> dict:
    logical: dict[int, dict] = {}
    for record in catalog["records"]:
        for alias in record["logical_sound_aliases"]:
            logical[int(alias["logical_id"].removeprefix("$"), 16)] = record
    target = output / "assets/audio"
    target.mkdir(parents=True, exist_ok=True)
    result = {}
    for logical_id in sorted(ids):
        record = logical.get(logical_id)
        if not record:
            continue
        sustained = record.get("sustained_original_wav")
        exact_loop = (
            record["playback_class"] == "sustained"
            and record["sequence_record_id"] == 0
            and record["recorded_wav"]["path"].startswith("wav_bgm_full/")
        )
        if exact_loop:
            source = Path("out/audio") / record["recorded_wav"]["path"]
        elif record["playback_class"] == "sustained" and sustained:
            source = Path(sustained["wav"])
        else:
            source = Path("out/audio") / record["recorded_wav"]["path"]
        destination = target / f"sound_{logical_id:02X}_seq_{record['sequence_record_id']:02X}.wav"
        source_path = ROOT / source if not source.is_absolute() else source
        if exact_loop:
            loop = write_crossfaded_loop(
                source_path, destination, trim_startup=False,
                crossfade_seconds=0.1, mode="sequence_period_crossfaded",
            )
        elif record["playback_class"] == "sustained":
            loop = write_crossfaded_loop(source_path, destination)
        else:
            shutil.copy2(source_path, destination)
            loop = None
        result[str(logical_id)] = {
            "logicalId": logical_id,
            "sequenceId": record["sequence_record_id"],
            "playbackClass": record["playback_class"],
            "path": f"assets/audio/{destination.name}",
            "source": str(source),
            "loop": loop,
            "selectorValues": record["flow"]["selector_values"],
        }
    return result


def write_crossfaded_loop(source: Path, destination: Path, *, trim_startup: bool = True,
                           crossfade_seconds: float = 0.5,
                           mode: str = "crossfaded_capture") -> dict:
    """Remove capture startup and make a click-free circular PCM loop."""
    with wave.open(str(source), "rb") as stream:
        params = stream.getparams()
        if params.sampwidth != 2 or params.nchannels != 2:
            raise ValueError(f"expected stereo 16-bit PCM: {source}")
        samples = array("h")
        samples.frombytes(stream.readframes(params.nframes))
    if sys.byteorder != "little":
        samples.byteswap()
    rate = params.framerate
    first_active = next((frame for frame in range(params.nframes)
                         if max(abs(samples[frame * 2]), abs(samples[frame * 2 + 1])) >= 64), 0)
    start = min(params.nframes - rate * 3, first_active + rate) if trim_startup else 0
    end = params.nframes - rate // 2 if trim_startup else params.nframes
    if end - start < rate * 2:
        start, end = first_active, params.nframes
    fade = min(round(rate * crossfade_seconds), (end - start) // 4)
    middle = samples[(start + fade) * 2:(end - fade) * 2]
    blend = array("h")
    denominator = max(1, fade - 1)
    for frame in range(fade):
        head_weight = frame / denominator
        tail_weight = 1 - head_weight
        for channel in range(2):
            tail = samples[(end - fade + frame) * 2 + channel]
            head = samples[(start + frame) * 2 + channel]
            blend.append(round(tail * tail_weight + head * head_weight))
    output_samples = array("h", middle)
    output_samples.extend(blend)
    encoded = array("h", output_samples)
    if sys.byteorder != "little":
        encoded.byteswap()
    with wave.open(str(destination), "wb") as stream:
        stream.setnchannels(2)
        stream.setsampwidth(2)
        stream.setframerate(rate)
        stream.writeframes(encoded.tobytes())
    seconds = len(output_samples) / 2 / rate
    return {
        "mode": mode,
        "startSeconds": 0,
        "endSeconds": round(seconds, 6),
        "crossfadeSeconds": round(fade / rate, 6),
        "sourceActiveSeconds": round(first_active / rate, 6),
        "sourceSliceSeconds": [round(start / rate, 6), round(end / rate, 6)],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-install", action="store_true")
    ap.add_argument("--skip-bundle", action="store_true")
    args = ap.parse_args()

    ir = read_json(ROOT / "docs/scenario/scenario_ir_v000.json")
    all_nodes = {node["id"]: node for node in ir["nodes"]}
    selected = [all_nodes[node_id] for node_id in NODE_ORDER]
    backgrounds, silhouettes, audio = collect_resource_ids(selected)

    if OUTPUT.exists():
        shutil.rmtree(OUTPUT)
    OUTPUT.mkdir(parents=True)
    assets = {
        "backgrounds": copy_backgrounds(
            backgrounds,
            read_json(ROOT / "out/backgrounds/background_manifest_rom_v000.json"),
            OUTPUT,
        ),
        "silhouettes": copy_silhouettes(
            silhouettes,
            read_json(ROOT / "out/silhouettes/silhouette_manifest_oam_v000.json"),
            OUTPUT,
        ),
        "audio": copy_audio(
            audio,
            read_json(ROOT / "docs/scenario/disasm/audio_catalog_v000.json"),
            OUTPUT,
        ),
    }

    nodes = {}
    node_offsets = {}
    offset = 0
    for source in selected:
        node_offsets[source["id"]] = offset
        events = [normalize_event(event) for event in source["events"]]
        offset += len(events)
        nodes[source["id"]] = {
            "id": source["id"],
            "readyCursor": source["ready_cursor"]["lorom"],
            "bitBuffer": source["ready_cursor"]["bit_buffer"],
            "termination": source["termination"],
            "events": events,
        }
    payload = {
        "format": "kamaitachi-scenario-scan-player-data",
        "version": 0,
        "scope": "new-game opening through restaurant seating ($06:8E38 / $08:AC08)",
        "sourceIr": "docs/scenario/scenario_ir_v000.json",
        "startNode": NODE_ORDER[0],
        "convergenceNode": CONVERGENCE_NODE,
        "endNode": END_NODES[0],
        "endNodes": END_NODES,
        "nodeOrder": NODE_ORDER,
        "nodeOffsets": node_offsets,
        "totalEvents": offset,
        "flow": FLOW,
        "choices": CHOICES,
        "visibleControls": {str(key): value for key, value in VISIBLE_CONTROLS.items()},
        "assets": assets,
        "nodes": nodes,
    }
    GENERATED.mkdir(parents=True, exist_ok=True)
    generated = GENERATED / "scenario-data.js"
    generated.write_text(
        "// Generated by tools/build_scenario_player.py; do not edit.\n"
        "export const PLAYER_DATA = "
        + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        + ";\n",
        encoding="utf-8",
    )
    (OUTPUT / "scenario_player_data_v000.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (OUTPUT / "player_manifest_v000.json").write_text(
        json.dumps({
            "format": payload["format"],
            "version": 0,
            "scope": payload["scope"],
            "statistics": {
                "node_count": len(nodes),
                "event_count": offset,
                "background_count": len(assets["backgrounds"]),
                "silhouette_count": len(assets["silhouettes"]),
                "audio_count": len(assets["audio"]),
                "choice_count": len(CHOICES),
            },
            "entrypoint": "index.html",
            "file_protocol_compatible": True,
        }, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"generated {len(nodes)} nodes / {offset} events")
    print(f"assets: BG={len(assets['backgrounds'])}, OAM={len(assets['silhouettes'])}, audio={len(assets['audio'])}")

    if not args.skip_install:
        install = ["corepack", "pnpm@10.15.1", "install"]
        if (PLAYER / "pnpm-lock.yaml").exists():
            install.append("--frozen-lockfile")
        subprocess.run(install, cwd=PLAYER, check=True)
    if not args.skip_bundle:
        subprocess.run(["corepack", "pnpm@10.15.1", "run", "build"], cwd=PLAYER, check=True)
        subprocess.run([str(ROOT / ".venv/bin/python"), str(ROOT / "tools/validate_scenario_player.py")],
                       cwd=ROOT, check=True)
    print(OUTPUT / "index.html")


if __name__ == "__main__":
    main()

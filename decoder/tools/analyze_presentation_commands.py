"""Extract the two scenario-facing generic dispatch layers.

``$103B`` dispatches a small bank-$00 engine service by indexing $00:8DD3.
``$103A`` writes a presentation command to $1C84; the bank-$03 picture-effect
driver validates it against $53 and dispatches through $03:BB53.

The JSON deliberately keeps structural names when an exact on-screen name
would require an emulator trace.  It also records only values reached by a
control-flow traversal from the real initialized scenario cursors: a linear
scan is invalid because embedded jump pointers are not Huffman tokens.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict, deque
from pathlib import Path

import disasm_scenario as ds
from disasm65816 import OP, fmt_operand_state, mode_size
from romlib import file_to_lorom, load_rom, lorom_to_file
from script_graph import decode_segment


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "scenario" / "disasm" / "presentation_commands_v000.json"
ASM_OUT = ROOT / "docs" / "scenario" / "disasm" / "presentation_commands_v000.asm"

SERVICE_TABLE_CPU = 0x008DD3
SERVICE_COUNT = 0x2F                  # IDs $00-$2E (47 entries)
PRESENTATION_TABLE_CPU = 0x03BB53
PRESENTATION_COUNT = 0x53             # IDs $00-$52 (83 entries)

# Ready-to-read states produced by the real $9A4A initial-cursor routine, plus
# the independently calibrated opening cursor used by the readable renderer.
SCRIPT_ROOTS = (
    (0x05, 0xFCE2, 0, 0x01C7, "launcher_path_0"),
    (0x05, 0xFD02, 0, 0x000A, "launcher_path_1"),
    (0x05, 0xFE32, 0, 0x0096, "new_game_story"),
    (0x05, 0xFE79, 7, None, "opening_text"),
)


# Names assert only behavior visible in the bank-$00 routine itself or in a
# BRK #$1C service already decoded by analyze_scenario_services.py.
SERVICE_FACTS = {
    0x00: ("nop", "none"),
    0x01: ("enqueue_visual_command_00_param_0003", "visual_queue"),
    0x02: ("run_ui_initializer_009142", "ui"),
    0x03: ("wait_ui_ready_then_open_subsystem_0", "ui"),
    0x04: ("open_subsystem_2", "ui"),
    0x05: ("run_external_service_01dbd5", "engine"),
    0x06: ("set_presentation_pending_bit_1", "presentation_state"),
    0x07: ("set_presentation_pending_bit_0", "presentation_state"),
    0x08: ("run_sprite_command", "visual"),
    0x09: ("nop", "none"), 0x0A: ("nop", "none"),
    0x0B: ("nop", "none"), 0x0C: ("nop", "none"),
    0x0D: ("nop", "none"),
    0x0E: ("set_presentation_pending_bit_3", "presentation_state"),
    0x0F: ("set_presentation_pending_bit_4", "presentation_state"),
    0x10: ("set_presentation_pending_bit_5", "presentation_state"),
    0x11: ("save_layer_state_and_enable_bg2_main", "ppu_layer"),
    0x12: ("restore_layer_state_and_disable_bg2_main", "ppu_layer"),
    0x13: ("nop", "none"), 0x14: ("nop", "none"),
    0x15: ("nop", "none"), 0x16: ("nop", "none"),
    0x17: ("read_state_service_04_for_profile", "state"),
    0x18: ("initialize_new_game_or_profile_state", "ui_state"),
    0x19: ("commit_profile_state_variant_0", "ui_state"),
    0x1A: ("commit_profile_state_variant_1", "ui_state"),
    0x1B: ("select_first_available_profile", "ui_state"),
    0x1C: ("profile_selector_to_ui_result", "ui_state"),
    0x1D: ("clear_state_selector_03df", "state"),
    0x1E: ("set_or_clear_persistent_flag_7f_from_03df", "state"),
    0x1F: ("increment_ui_result", "ui_state"),
    0x20: ("query_mode_0_to_ui_result", "ui_state"),
    0x21: ("query_mode_1_to_ui_result", "ui_state"),
    0x22: ("query_mode_2_to_ui_result", "ui_state"),
    0x23: ("render_choice_rows", "ui"),
    0x24: ("route_state_service_98_then_03", "state"),
    0x25: ("reset_subsystems_and_switch_cursor_2f_e80d", "launcher"),
    0x26: ("conditional_async_cleanup", "scheduler"),
    0x27: ("render_choice_cursor", "ui"),
    0x28: ("clear_state_bit_3_and_mark_pending", "state"),
    0x29: ("set_state_bit_3", "state"),
    0x2A: ("run_external_service_00ea48", "engine"),
    0x2B: ("run_external_service_00ea67", "engine"),
    0x2C: ("save_bg2_tile_state_and_set_091a_bit_2", "ppu_layer"),
    0x2D: ("restore_bg2_tile_state_and_clear_091a_bit_2", "ppu_layer"),
    0x2E: ("profile_and_state_tests_to_ui_result", "ui_state"),
}

# Names below describe only behavior proven by the static instruction/data
# flow.  They deliberately avoid content labels (snow, lightning, etc.) that
# would require decoded assets or an emulator image.  ``confirmed_static``
# means the operation and constants are sufficient to reproduce the effect;
# ``structural`` names an exact state transition but not its perceived image.
PRESENTATION_FACTS = {
    0x00: ("finish_or_cancel_picture_effect_slots", "confirmed_static",
           "Finish/cancel active picture-effect slots, then signal completion."),
    0x01: ("palette_luma_lookup_transform_and_commit", "confirmed_static",
           "Map palette entries through the ROM RGB-to-luma lookup and commit the target palette."),
    0x02: ("palette_max_component_transform_and_commit", "confirmed_static",
           "Build a target palette from each color's maximum RGB component and commit it."),
    0x03: ("palette_complement_colorspace_transform_and_commit", "confirmed_static",
           "Complement RGB15 colors, transform their components through ROM lookup tables, and commit."),
    0x08: ("run_overlay_animation_duration_0c", "structural",
           "Run the shared overlay-animation driver with duration/state value $000C."),
    0x09: ("run_overlay_animation_duration_18", "structural",
           "Run the shared overlay-animation driver with duration/state value $0018."),
    0x0A: ("run_shared_graphics_transfer_effect", "structural",
           "Shared graphics-transfer handler; exact alias of command $27."),
    0x0B: ("run_overlay_transfer_variant_0", "structural",
           "Run the shared overlay/tile transfer path with selector $24B6=0."),
    0x0F: ("upload_graphics_4e0c_and_enable_bg1", "confirmed_static",
           "Upload the $4E:0C graphics block and enable BG1 on main and sub screens."),
    0x10: ("upload_graphics_4e0c", "confirmed_static",
           "Upload the $4E:0C graphics block without changing the layer mask."),
    # This handler fills target CGRAM with $7FFF and is used immediately before
    # the camera-shutter sound/text, so the visible effect is a white flash.
    0x11: ("camera_flash_white", "confirmed_static",
           "Fill the target CGRAM palette with RGB15 white ($7FFF); used with the shutter sound."),
    0x1F: ("start_luma_palette_transform", "confirmed_static",
           "Build the luma-lookup target palette and start transition program $0400."),
    0x20: ("start_max_component_palette_transform", "confirmed_static",
           "Build the maximum-component target palette and start transition program $0400."),
    0x22: ("master_brightness_ramp_15_to_0_fast", "confirmed_static_runtime",
           "Write INIDISP brightness 15..0 over 44 frames, then run cleanup; direction confirmed by MesenCE trace."),
    0x24: ("disable_overlay_animation_mode", "confirmed_static",
           "Clear $1CF2 and clear mask $80FF in renderer state $1611."),
    0x25: ("enable_overlay_animation_mode_1", "confirmed_static",
           "Set $1CF2=1 and set mask $8080 in renderer state $1611."),
    0x27: ("run_shared_graphics_transfer_effect", "structural",
           "Exact handler alias of command $0A."),
    0x2A: ("run_scanline_table_effect_variant_1", "structural",
           "Exact handler alias of $13; select the variant-1 scanline calculation path."),
    0x2C: ("blink_bg2_each_frame_until_cancelled", "confirmed_static",
           "Alternately disable and enable main-screen BG2 every frame until its async slot is cancelled."),
    0x31: ("run_table_driven_white_palette_flashes", "confirmed_static",
           "Alternate black/white palette fills using the fixed delay table at $03:8F54."),
    0x32: ("complete_immediately_no_effect", "confirmed_static",
           "Signal presentation completion and return; exact alias of command $3E."),
    0x33: ("increment_effect_counter_24aa", "confirmed_static",
           "Increment $24AA, which terminates/advances the associated window-motion worker."),
    0x35: ("blink_bg2_21_frames", "confirmed_static",
           "Blink main-screen BG2 for 21 frames (four-frame phases), ending with BG2 enabled."),
    0x37: ("run_overlay_transfer_variant_1", "structural",
           "Run the shared overlay/tile transfer path with selector $24B6=1."),
    0x39: ("increment_effect_counter_5d40", "confirmed_static",
           "Increment $5D40, the stop/advance counter consumed by the associated animation worker."),
    0x3E: ("complete_immediately_no_effect", "confirmed_static",
           "Signal presentation completion and return; exact handler alias of command $32."),
    0x40: ("random_interval_white_palette_flashes_until_cancelled", "confirmed_static",
           "Repeatedly fill the palette white after pseudo-random 8..71-frame delays until cancelled."),
    0x45: ("master_brightness_ramp_15_to_0", "confirmed_static",
           "Write INIDISP brightness 15..0 with eight ticks per level, then run cleanup."),
    0x47: ("set_motion_table_variant_2", "confirmed_static",
           "Set motion-table selector $5D42 to 2."),
    0x48: ("set_motion_table_variant_3", "confirmed_static",
           "Set motion-table selector $5D42 to 3."),
    0x49: ("set_motion_table_variant_1", "confirmed_static",
           "Set motion-table selector $5D42 to 1."),
    0x4A: ("set_motion_table_variant_0", "confirmed_static",
           "Set motion-table selector $5D42 to 0."),
    0x50: ("progressively_mask_wram_buffer_2c00", "confirmed_static",
           "Progressively clear pseudo-random bit masks in $7F:0000-$7F:2BFF and upload the buffer."),
    0x51: ("progressively_mask_wram_buffer_3800", "confirmed_static",
           "Progressively clear pseudo-random bit masks in $7F:0000-$7F:37FF and upload the buffer."),
}

# Human-facing names confirmed by an unmodified-ROM MesenCE run.  Each command
# replaced the natural $45 mailbox value only at the real $03:BB08 worker
# entry; scheduler, background, PPU state, and handler code remained genuine.
# Content-independent geometry is named directly.  Palette/silhouette and UI
# names describe the observed initialized scenario baseline.
PRESENTATION_RUNTIME_FACTS = {
    0x05: ("vertical_squeeze_to_center", "Compress the image vertically while black closes from top and bottom."),
    0x06: ("vertical_scanline_stretch_distortion", "Stretch successive scanlines into long vertical streaks."),
    0x07: ("bottom_up_scanline_shutter", "Cover the image from the bottom with spaced horizontal scanlines."),
    0x0C: ("circular_iris_close", "Close a circular iris to black."),
    0x12: ("gold_tint_silhouette_hold", "Replace the silhouette layer with a gold/yellow palette and hold it."),
    0x15: ("whiteout_preserve_silhouette", "Fade the field to white while retaining the silhouette shape."),
    0x16: ("rapid_whiteout_preserve_silhouette", "Rapid white wash ending with the silhouette isolated on white."),
    0x18: ("vertical_slit_close", "Close black masks from left and right to a vertical slit."),
    0x1A: ("random_pixel_dissolve_to_black", "Dissolve the image into black with a pseudo-random pixel pattern."),
    0x1C: ("horizontal_slit_close", "Close black masks from top and bottom to a horizontal slit."),
    0x1D: ("red_noise_silhouette_dissolve", "Apply a dark-red noise dissolve that leaves a red silhouette field."),
    0x1E: ("four_blade_diagonal_iris_close", "Close four rotating diagonal black blades toward the center."),
    0x22: ("master_brightness_fade_out_fast_44f", "Decrease INIDISP brightness 15 to 0 in 44 frames."),
    0x23: ("whiteout_silhouette_immediate", "Immediately isolate the silhouette on a white field."),
    0x28: ("cyan_palette_flash", "Morph to a cyan/green palette and return."),
    0x2E: ("stepped_vertical_slit_close", "Close multiple vertical black regions toward the center."),
    0x2F: ("horizontal_line_collapse", "Collapse the picture to a thin horizontal line, then black."),
    0x3A: ("red_diagonal_wipe_to_silhouette", "Sweep diagonal red bands across the image and leave a red silhouette field."),
    0x3C: ("white_to_cyan_palette_flash", "Flash toward white, then settle on a cyan/blue palette."),
    0x3D: ("white_flash_to_luma_palette", "Flash white, then settle on a low-saturation/luma palette."),
    0x41: ("profile_start_menu_three_options", "Show the profile greeting/start menu with three choices."),
    0x42: ("resume_or_restart_menu", "Show the bookmark resume-versus-start-over menu."),
    0x43: ("chapter_or_restart_menu", "Show the chapter-start-versus-start-over menu."),
    0x44: ("delete_bookmark_confirmation_menu", "Show the bookmark deletion confirmation menu."),
    0x45: ("master_brightness_fade_out_slow", "Decrease INIDISP brightness 15 to 0 with eight ticks per level."),
    0x46: ("profile_start_menu_three_options_variant", "Show the three-choice profile/start menu variant."),
    0x4B: ("sparkle_and_end_glyph_animation", "Animate small white sparkles followed by the end glyph."),
    0x52: ("profile_start_menu_two_options", "Show the profile/start menu with two choices."),
}


def hx(v: int, n: int = 2) -> str:
    return f"${v:0{n}X}"


def cpu(bank: int, addr: int) -> str:
    return f"${bank:02X}:{addr:04X}"


def read_ptr_table(rom: bytes, address: int, count: int) -> list[int]:
    off = lorom_to_file(address)
    return [int.from_bytes(rom[off + i * 2: off + i * 2 + 2], "little")
            for i in range(count)]


def reachable_commands(rom: bytes) -> dict:
    queue = deque((b, a, bit, bitbuf, role) for b, a, bit, bitbuf, role in SCRIPT_ROOTS)
    seen = set()
    counts = {0x103A: Counter(), 0x103B: Counter()}
    callers: dict[int, dict[int, list[str]]] = {
        0x103A: defaultdict(list), 0x103B: defaultdict(list)
    }
    errors = []
    while queue:
        bank, addr, bit, bitbuf, role = queue.popleft()
        key = (lorom_to_file((bank << 16) | addr), bit)
        if key in seen:
            continue
        seen.add(key)
        try:
            events, branch = decode_segment(
                rom, bank, addr, bit, max_tokens=10000, bitbuf=bitbuf
            )
        except Exception as exc:  # retain evidence instead of silently dropping a node
            errors.append({"node": f"${bank:02X}:{addr:04X}.{bit}", "error": str(exc)})
            continue
        node = f"${bank:02X}:{addr:04X}.{bit}"
        for event in events:
            if event[0] == "ctrl" and event[1] in counts and event[2]:
                token, value = event[1], event[2][0]
                counts[token][value] += 1
                if len(callers[token][value]) < 8:
                    callers[token][value].append(node)
            elif event[0] == "cjmp":
                p = event[3]
                queue.append((p.target_lorom >> 16, p.target_lorom & 0xFFFF,
                              p.target_bit, p.target_bitbuf, role))
        if branch:
            for p in branch[1]:
                queue.append((p.target_lorom >> 16, p.target_lorom & 0xFFFF,
                              p.target_bit, p.target_bitbuf, role))
    return {
        "node_count": len(seen),
        "errors": errors,
        "tokens": {
            hx(token, 4): [
                {"value": hx(value, 4), "count": count,
                 "sample_caller_nodes": callers[token][value]}
                for value, count in sorted(counter.items())
            ] for token, counter in counts.items()
        },
    }


def decode_primary_cfg(rom: bytes, bank: int, start: int, limit: int = 2048) -> dict:
    """Fingerprint one indirect handler without recursively entering callees."""
    todo = deque([(lorom_to_file((bank << 16) | start), False, False)])
    seen = set()
    calls = set()
    writes = set()
    brks = set()
    constants = set()
    truncated = False
    while todo and len(seen) < limit:
        off, m8, x8 = todo.popleft()
        while len(seen) < limit:
            state = (off, m8, x8)
            if state in seen or not (lorom_to_file((bank << 16) | 0x8000) <= off <
                                     lorom_to_file(((bank + 1) << 16) | 0x8000)):
                break
            seen.add(state)
            op = rom[off]
            mnemonic, mode = OP[op]
            size = mode_size(op, mode, m8, x8)
            if op == 0x00:
                sig = rom[off + 1]
                mnemonic = "BRKCALL"
                if sig == 0x1C:
                    size = 3
                    brks.add(f"$1C:{rom[off + 2]:02X}")
                else:
                    size = 2 + {0x00: 2, 0x01: 1, 0x03: 2, 0x10: 1}.get(sig, 0)
                    brks.add(hx(sig))
                operand = ""
            elif op == 0x02:
                sig = rom[off + 1]
                mnemonic = "COPCALL"
                size = sig + 3
                brks.add(f"COP:{sig:02X}")
                operand = ""
            else:
                operand = fmt_operand_state(op, mode, rom, off, size)
            if mnemonic in ("JSR", "JSL"):
                calls.add(operand)
            if mnemonic in ("STA", "STX", "STY", "STZ", "TSB", "TRB"):
                writes.add(operand)
            if mnemonic in ("LDA", "LDX", "LDY") and operand.startswith("#$"):
                constants.add(operand)
            next_off = off + size
            if op == 0xC2:
                flags = rom[off + 1]
                if flags & 0x20: m8 = False
                if flags & 0x10: x8 = False
            elif op == 0xE2:
                flags = rom[off + 1]
                if flags & 0x20: m8 = True
                if flags & 0x10: x8 = True
            target = ds.direct_target(rom, off, mode, size)
            if mnemonic in ("JMP", "JML", "BRA", "BRL"):
                if target is not None:
                    todo.append((target, m8, x8))
                break
            if mode in ("rel8", "rel16") and target is not None:
                todo.append((target, m8, x8))
            if mnemonic in ("RTS", "RTL", "RTI", "STP"):
                break
            off = next_off
    if todo or len(seen) >= limit:
        truncated = True
    categories = []
    if any(x in writes for x in ("$0377", "$0378")):
        categories.append("ppu_layer_control")
    if any(x in writes for x in ("$166E", "$1670", "$0100")):
        categories.append("render_or_palette_dirty")
    if "$0B9A" in writes:
        categories.append("returns_ui_value")
    if "$1C84" in writes:
        categories.append("presentation_lifecycle")
    if any(x.startswith("$02") for x in calls):
        categories.append("graphics_subsystem_call")
    return {
        "primary_cfg_instruction_states": len(seen),
        "truncated": truncated,
        "direct_calls": sorted(calls),
        "direct_writes": sorted(writes),
        "inline_services": sorted(brks),
        "immediate_loads": sorted(constants),
        "structural_categories": categories,
    }


def emit_presentation_asm(rom: bytes, pointers: list[int], path: Path) -> dict:
    # Reuse the width-aware scenario disassembler with a bank-$03 map.  This
    # runs in a short-lived analyzer process, so changing module configuration
    # here cannot affect another generator.
    ds.CORE_START = lorom_to_file(0x038000)
    ds.CORE_END = lorom_to_file(0x048000)
    table_off = lorom_to_file(PRESENTATION_TABLE_CPU)
    ds.TABLES = (
        ds.Table(table_off, table_off + PRESENTATION_COUNT * 2,
                 "ptr16", "presentation_command_table", PRESENTATION_COUNT),
        ds.Table(ds.CORE_END, ds.CORE_END, "ptr16", "layout_handler_table", 0),
    )
    ds.NAMES = {
        lorom_to_file(0x03BB08): "picture_effect_driver",
        lorom_to_file(0x03BB50): "dispatch_presentation_command",
        lorom_to_file(0x03BCD9): "snapshot_ppu_scroll_state",
    }
    for command, pointer in enumerate(pointers):
        ds.NAMES.setdefault(lorom_to_file((0x03 << 16) | pointer),
                            f"presentation_command_{command:02x}")
    ds.X8_ROOTS = set()
    insns, seeds, conflicts = ds.analyse(rom)
    labels = ds.make_labels(insns, seeds, rom)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(ds.emit_listing(rom, insns, labels), encoding="utf-8")
    return {
        "path": str(path),
        "decoded_instruction_count": len(insns),
        "decoded_byte_count": sum(i.size for i in insns.values()),
        "width_conflicts": conflicts,
    }


def analyze(rom: bytes, asm_path: Path) -> dict:
    usage = reachable_commands(rom)
    usage_by_token = {
        token: {int(e["value"][1:], 16): e for e in entries}
        for token, entries in usage["tokens"].items()
    }
    service_ptrs = read_ptr_table(rom, SERVICE_TABLE_CPU, SERVICE_COUNT)
    services = []
    for index, pointer in enumerate(service_ptrs):
        name, kind = SERVICE_FACTS[index]
        use = usage_by_token["$103B"].get(index)
        services.append({
            "id": hx(index), "handler": cpu(0x00, pointer),
            "name": name, "kind": kind,
            "reachable_use_count": 0 if use is None else use["count"],
            "aliases": [hx(i) for i, p in enumerate(service_ptrs) if p == pointer and i != index],
        })
    presentation_ptrs = read_ptr_table(rom, PRESENTATION_TABLE_CPU, PRESENTATION_COUNT)
    presentation = []
    for index, pointer in enumerate(presentation_ptrs):
        use = usage_by_token["$103A"].get(index)
        item = {
            "id": hx(index), "handler": cpu(0x03, pointer),
            "reachable_use_count": 0 if use is None else use["count"],
            "aliases": [hx(i) for i, p in enumerate(presentation_ptrs) if p == pointer and i != index],
        }
        if index in PRESENTATION_FACTS:
            (item["name"], item["semantic_confidence"],
             item["static_semantics"]) = PRESENTATION_FACTS[index]
        else:
            item["name"], item["semantic_confidence"] = (
                f"picture_effect_{index:02x}", "structural_id_only"
            )
            item["static_semantics"] = None
        if index in PRESENTATION_RUNTIME_FACTS:
            item["static_name"] = item["name"]
            item["name"], item["runtime_semantics"] = PRESENTATION_RUNTIME_FACTS[index]
            item["semantic_confidence"] = "confirmed_runtime_baseline"
        item.update(decode_primary_cfg(rom, 0x03, pointer))
        presentation.append(item)
    asm = emit_presentation_asm(rom, presentation_ptrs, asm_path)
    return {
        "source": {
            "scenario_engine_service_token": "$103B",
            "engine_service_dispatcher": "$00:8DBE",
            "engine_service_table": "$00:8DD3 ($2F pointers)",
            "scenario_presentation_token": "$103A",
            "presentation_mailbox": "$7E:1C84",
            "presentation_driver": "$03:BB08",
            "presentation_dispatcher": "$03:BB50",
            "presentation_table": "$03:BB53 ($53 pointers)",
        },
        "invariants": {
            "$103B": "$15D6 is used directly as a 16-bit table index; valid IDs are $00-$2E",
            "$103A": "$15D6 is stored in $1C84; driver clamps values >=$53 to zero, sets bit15 while active, then dispatches ID $00-$52",
            "usage_scan": "BFS over JMP, conditional-JMP, and every choice from four initialized script states; embedded pointers are never scanned as text",
        },
        "reachable_usage": usage,
        "engine_services": services,
        "presentation_commands": presentation,
        "presentation_disassembly": asm,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=OUT)
    parser.add_argument("--asm-output", type=Path, default=ASM_OUT)
    args = parser.parse_args()
    rom = load_rom()
    result = analyze(rom, args.asm_output)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    used_services = sum(e["reachable_use_count"] > 0 for e in result["engine_services"])
    used_presentation = sum(e["reachable_use_count"] > 0 for e in result["presentation_commands"])
    print(args.output)
    print(args.asm_output)
    print(f"engine services: {used_services}/{SERVICE_COUNT} reached")
    print(f"presentation commands: {used_presentation}/{PRESENTATION_COUNT} reached")


if __name__ == "__main__":
    main()

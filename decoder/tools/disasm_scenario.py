"""Reproducible disassembly inventory for Kamaitachi's scenario engine.

This is deliberately stricter than ``disasm65816.py``: it separates known
pointer tables from code, follows direct control flow, propagates M/X width
state, and emits both an assembly-style listing and a machine-readable map.
The ROM uses BRK/COP as inline macro calls; these are shown explicitly rather
than silently interpreting their signatures as ordinary instructions.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path

from disasm65816 import OP, fmt_operand_state, mode_size
from romlib import file_to_lorom, load_rom, lorom_to_file


ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "docs" / "scenario" / "disasm"

# The self-contained script interpreter/renderer/effect layer.  $00:B51C is
# the next subsystem (sound-driver initialisation).
CORE_START = lorom_to_file(0x009533)
CORE_END = lorom_to_file(0x00B51C)


@dataclass(frozen=True)
class Table:
    start: int
    end: int
    kind: str
    name: str
    count: int


TABLES = (
    Table(lorom_to_file(0x00958E), lorom_to_file(0x00961A), "ptr16", "prepass_handler_table", 0x46),
    Table(lorom_to_file(0x0096FF), lorom_to_file(0x00975D), "ptr16", "glyph_class_handler_table", 0x2F),
    Table(lorom_to_file(0x009D39), lorom_to_file(0x009D59), "ptr16", "flow_table_t0", 0x10),
    Table(lorom_to_file(0x009D59), lorom_to_file(0x009D79), "ptr16", "flow_table_t1", 0x10),
    Table(lorom_to_file(0x009D79), lorom_to_file(0x009D99), "ptr16", "flow_table_t2", 0x10),
    Table(lorom_to_file(0x009D99), lorom_to_file(0x009DB9), "ptr16", "flow_table_t3_draw", 0x10),
    Table(lorom_to_file(0x009DB9), lorom_to_file(0x009DD9), "ptr16", "flow_table_t4", 0x10),
    Table(lorom_to_file(0x00A0DD), lorom_to_file(0x00A0E7), "ptr16", "layout_handler_table", 0x05),
    Table(lorom_to_file(0x00A905), lorom_to_file(0x00A90D), "ptr16", "layout_post_handler_table", 0x04),
    # Separators embedded between the generated COP callback stubs.
    Table(lorom_to_file(0x009FB0), lorom_to_file(0x009FB1), "raw8", "callback_separator_0", 0x01),
    Table(lorom_to_file(0x009FDC), lorom_to_file(0x009FDE), "raw8", "callback_separator_1", 0x02),
    Table(lorom_to_file(0x009FF4), lorom_to_file(0x009FF5), "raw8", "callback_separator_2", 0x01),
    # The logical indexed base is $B490. IDs 0..2 never dispatch and their
    # three would-be words overlap the preceding routine. Actual pointers for
    # the used IDs 3..45 occupy $B496..$B51B.
    Table(lorom_to_file(0x00B496), lorom_to_file(0x00B51C), "ptr16", "effect_handler_table_ids_03_45", 0x43),
)


NAMES_CPU = {
    0x009533: "ring_index_plus_one",
    0x00953A: "scenario_engine_main",
    0x009551: "scenario_main_loop",
    0x009559: "run_prepass_handler",
    0x009585: "dispatch_prepass_handler",
    0x00969D: "glyph_buffer_return",
    0x0096B0: "glyph_buffer_helper_long",
    0x0096EE: "dispatch_glyph_class",
    0x0097C4: "build_choice_text",
    0x009881: "compare_progress_flag_ge",
    0x009886: "compare_progress_flag_lt",
    0x00989A: "load_buffer_pointer",
    0x0098B3: "consume_one_buffer_value",
    0x0098BF: "consume_one_buffer_value_alt",
    0x009820: "scan_choice_script",
    0x009996: "save_read_cursor",
    0x00999D: "restore_read_cursor",
    0x009B98: "buffer_guard_long",
    0x009A06: "decode_display_batch",
    0x009A4A: "init_script_bitreader",
    0x009A81: "read_control_arguments",
    0x009AA6: "read_choice_arguments",
    0x009ADE: "read_generic_arguments",
    0x009B06: "read_huffman_token",
    0x009B44: "append_token_a",
    0x009B46: "append_token_dp0d",
    0x009BBE: "read_embedded_pointer",
    0x009C18: "resolve_embedded_pointer",
    0x009C47: "load_flow_arguments",
    0x009C60: "decode_until_page_boundary",
    0x009C99: "decode_page_for_draw",
    0x009CED: "execute_flow_token",
    0x009D0C: "dispatch_flow_t0",
    0x009D12: "dispatch_flow_t1",
    0x009D18: "dispatch_flow_t2",
    0x009D1E: "dispatch_flow_t3_draw",
    0x009D24: "dispatch_flow_t4",
    0x009D2A: "flow_handler_index",
    0x009DD9: "flow_noop",
    0x009DE5: "flow_choice_commit",
    0x009E28: "flow_cjmp_ge",
    0x009E36: "flow_cjmp_lt",
    0x009E45: "flow_cjmp_eq",
    0x009E53: "flow_cjmp_ne",
    0x009E67: "flow_jump",
    0x009E7D: "save_page_history",
    0x009F2F: "flow_record_token",
    0x009F35: "flow_force_page_end",
    0x009F3F: "expand_punctuation",
    0x009F63: "expand_name_slot",
    0x009FB1: "layout_callback_variant_1",
    0x00A00B: "layout_callback_variant_3",
    0x00A2B4: "execute_effect_token_long",
    0x00A2B8: "execute_effect_token",
    0x00A2DA: "load_effect_arguments",
    0x00A0B5: "layout_token_dispatch",
    0x00A0E7: "layout_handler_0",
    0x00A10D: "layout_handler_0_advance_line",
    0x00A11F: "layout_handler_1",
    0x00A157: "layout_handler_1_newline_return",
    0x00A197: "layout_handler_2",
    0x00A208: "layout_handler_3",
    0x00A272: "layout_handler_4",
    0x00A4D8: "choice_input_step",
    0x00A5BE: "render_choice_rows",
    0x00A560: "render_choice_glyph_variant_0_return",
    0x00A640: "render_choice_cursor",
    0x00A66D: "render_choice_cursor_return",
    0x00A707: "render_page_driver",
    0x00A70F: "render_page_driver_body",
    0x00A775: "render_page_driver_return",
    0x00A776: "render_page_tokens",
    0x00A814: "lookahead_page_tokens",
    0x00A8A7: "classify_layout_token",
    0x00A90D: "layout_post_0",
    0x00A919: "layout_post_1",
    0x00A91E: "layout_post_2",
    0x00A928: "layout_post_3",
    0x00A9BF: "set_async_sound_slot",
    0x00AA56: "set_async_sound_slot_2",
    0x00AA63: "set_async_sound_slot_3",
    0x00AA72: "update_async_sound_slots",
    0x00AB70: "wait_async_sound_slots",
    0x00ABA2: "async_slot_countdown",
    0x00ABAF: "finish_async_sound_slot",
    0x00ABDE: "async_slot_wait_kind",
    0x00ABEC: "async_slot_wait_all",
    0x00ADC0: "choice_cursor_input",
    0x00AE27: "choice_cursor_repeat_input",
    0x00B0C4: "release_background_resource",
    0x00B0D9: "effect_background_transition",
    0x00B12F: "effect_background_transition_tail",
    0x00B133: "effect_background_transition_next",
    0x00B1D1: "effect_background_release_tail",
    0x00B1DE: "effect_display_flag_set",
    0x00B1E4: "effect_display_flag_set_body",
    0x00B1ED: "effect_display_flag_clear",
    0x00B1F3: "effect_display_flag_clear_body",
    0x00B1FC: "effect_display_flag_assign",
    0x00B202: "effect_display_flag_assign_body",
    0x00B225: "effect_status_bit_update",
    0x00B35B: "effect_sprite_command",
    0x00B3DE: "effect_page_present",
    0x00A9F7: "track_async_sound",
    0x00AC02: "effect_newline",
    0x00AC39: "effect_paragraph_sync",
    0x00AC63: "effect_cursor_x",
    0x00AC70: "effect_cursor_y",
    0x00AC7F: "effect_clear_page",
    0x00AEC6: "effect_reset_text_speed",
    0x00AF26: "effect_play_sound_sync_policy",
    0x00AF62: "effect_wait_sound",
    0x00B405: "effect_state_mark_0",
    0x00B40D: "effect_state_mark_1",
    0x00B415: "effect_state_mark_2",
    0x00B48E: "effect_engine_subcommand_60",
    0x00B495: "effect_noop",
}
NAMES = {lorom_to_file(addr): name for addr, name in NAMES_CPU.items()}
X8_ROOTS = {lorom_to_file(addr) for addr in (0x00A10D, 0x00A157)}

@dataclass
class Insn:
    addr: int
    size: int
    raw: str
    mnemonic: str
    operand: str
    m8: bool
    x8: bool


def in_table(addr: int) -> bool:
    return any(t.start <= addr < t.end for t in TABLES)


def read_word(rom: bytes, off: int) -> int:
    return rom[off] | rom[off + 1] << 8


def direct_target(rom: bytes, off: int, mode: str, size: int) -> int | None:
    bank = file_to_lorom(off) >> 16
    if mode == "rel8":
        d = rom[off + 1] - (0x100 if rom[off + 1] & 0x80 else 0)
        return off + 2 + d
    if mode == "rel16":
        d = read_word(rom, off + 1)
        d -= 0x10000 if d & 0x8000 else 0
        return off + 3 + d
    if mode == "abs":
        value = read_word(rom, off + 1)
        if value < 0x8000:
            return None
        return lorom_to_file((bank << 16) | value)
    if mode == "long":
        value = read_word(rom, off + 1) | rom[off + 3] << 16
        try:
            return lorom_to_file(value)
        except ValueError:
            return None
    return None


def table_targets(rom: bytes) -> set[int]:
    result = set()
    for table in TABLES:
        if table.kind != "ptr16":
            continue
        for off in range(table.start, table.end, 2):
            value = read_word(rom, off)
            if 0x8000 <= value <= 0xFFFF:
                result.add(lorom_to_file(value))
    return {v for v in result if CORE_START <= v < CORE_END and not in_table(v)}


def direct_call_targets(rom: bytes) -> set[int]:
    """Find direct calls into the core, including calls from other banks.

    This is a seed discovery pass, not a disassembly pass. False positives are
    filtered by the target range/table map and later control-flow decoding.
    """
    result = set()
    for off, op in enumerate(rom[:-3]):
        if op == 0x22:  # JSL long
            cpu = read_word(rom, off + 1) | rom[off + 3] << 16
            if (cpu >> 16) == 0 and (cpu & 0xFFFF) >= 0x8000:
                target = lorom_to_file(cpu)
                if CORE_START <= target < CORE_END and not in_table(target):
                    result.add(target)
    return result


def analyse(rom: bytes) -> tuple[dict[int, Insn], set[int], list[str]]:
    # All named routines and every valid indirect-handler target are roots.
    layout_table = next(t for t in TABLES if t.name == "layout_handler_table")
    layout_targets = {
        lorom_to_file(read_word(rom, off))
        for off in range(layout_table.start, layout_table.end, 2)
    }
    special_x8 = layout_targets | X8_ROOTS
    seeds = {a for a in NAMES if CORE_START <= a < CORE_END and a not in special_x8}
    seeds |= table_targets(rom) - layout_targets
    # Most public entries use M16/X16. The layout dispatch explicitly sets X8
    # before its five-way indirect call, so those roots must retain X8.
    todo = deque((a, False, False) for a in sorted(seeds))
    todo.extend((a, False, True) for a in sorted(special_x8))
    seeds |= special_x8
    seen_states: set[tuple[int, bool, bool]] = set()
    insns: dict[int, Insn] = {}
    conflicts: list[str] = []

    while todo:
        off, m8, x8 = todo.popleft()
        while CORE_START <= off < CORE_END and not in_table(off):
            state = (off, m8, x8)
            if state in seen_states:
                break
            seen_states.add(state)
            op = rom[off]
            mnemonic, mode = OP[op]
            size = mode_size(op, mode, m8, x8)

            # The native handlers define both inline ABIs exactly:
            #
            # * BRK is a pseudo-JSL selected by its signature.  Only #$1C's
            #   target consumes one additional engine-subcommand byte.
            # * COP #n copies the following n+1 bytes onto the caller's stack,
            #   then advances the saved return PC over that record.  Its total
            #   encoded length is therefore n+3, including opcode/signature.
            if op == 0x00:
                sig = rom[off + 1]
                mnemonic = "BRKCALL"
                if sig == 0x1C:
                    size = 3
                    operand = f"#$1C, #${rom[off + 2]:02X}"
                else:
                    # #$00 is the cooperative-yield service and carries a
                    # 16-bit wait/mask word.  #$01 is the scheduler's compact
                    # set/clear record and carries one signal byte (the BRK
                    # signature itself is the operation byte).  #$03 carries
                    # a 16-bit controller mask.  Other signatures used by
                    # this core have no inline bytes (except #$1C above).
                    inline = {0x00: 2, 0x01: 1, 0x03: 2, 0x10: 1}.get(sig, 0)
                    size = 2 + inline
                    payload = rom[off + 2:off + size].hex(" ")
                    operand = f"#${sig:02X}" + (f", [{payload}]" if payload else "")
            elif op == 0x02:
                mnemonic = "COPCALL"
                sig = rom[off + 1]
                size = sig + 3
                payload = rom[off + 2:off + size].hex(" ")
                operand = f"#${sig:02X}" + (f", [{payload}]" if payload else "")
            else:
                operand = fmt_operand_state(op, mode, rom, off, size)

            item = Insn(off, size, rom[off:off + size].hex(" "), mnemonic,
                        operand, m8, x8)
            old = insns.get(off)
            if old and (old.size != size or old.mnemonic != mnemonic):
                conflicts.append(
                    f"${file_to_lorom(off):06X}: width conflict "
                    f"{old.mnemonic}/{old.size} vs {mnemonic}/{size}")
                break
            insns[off] = item

            next_off = off + size
            if op == 0xC2:  # REP
                flags = rom[off + 1]
                m8 = False if flags & 0x20 else m8
                x8 = False if flags & 0x10 else x8
            elif op == 0xE2:  # SEP
                flags = rom[off + 1]
                m8 = True if flags & 0x20 else m8
                x8 = True if flags & 0x10 else x8

            target = direct_target(rom, off, mode, size)
            if mnemonic in ("JSR", "JSL") and target is not None:
                if CORE_START <= target < CORE_END and not in_table(target):
                    todo.append((target, m8, x8))
            if mnemonic in ("JMP", "JML", "BRA", "BRL"):
                if target is not None and CORE_START <= target < CORE_END:
                    todo.append((target, m8, x8))
                break
            if mode in ("rel8", "rel16"):
                if target is not None and CORE_START <= target < CORE_END:
                    todo.append((target, m8, x8))
            if mnemonic in ("RTS", "RTL", "RTI", "STP"):
                break
            off = next_off

    return insns, seeds, conflicts


def make_labels(insns: dict[int, Insn], seeds: set[int], rom: bytes) -> dict[int, str]:
    labels = dict(NAMES)
    targets = set(seeds)
    for insn in insns.values():
        op = rom[insn.addr]
        _mnemonic, mode = OP[op]
        target = direct_target(rom, insn.addr, mode, insn.size)
        if target is not None and CORE_START <= target < CORE_END and not in_table(target):
            targets.add(target)
    for addr in sorted(targets):
        labels.setdefault(addr, f"loc_{file_to_lorom(addr):06X}")
    for table in TABLES:
        labels[table.start] = table.name
    return labels


def emit_listing(rom: bytes, insns: dict[int, Insn], labels: dict[int, str]) -> str:
    lines = [
        "; かまいたちの夜 (SFC) scenario engine disassembly v000",
        "; Generated by tools/disasm_scenario.py; addresses are LoROM CPU addresses.",
        "; BRKCALL/COPCALL are game-specific inline macro calls, not normal traps.",
        f".bank ${file_to_lorom(CORE_START) >> 16:02X}",
        f".org ${file_to_lorom(CORE_START) & 0xFFFF:04X}",
        "",
    ]
    table_at = {t.start: t for t in TABLES}
    off = CORE_START
    while off < CORE_END:
        if off in table_at:
            table = table_at[off]
            lines.append(f"{table.name}:")
            if table.kind == "ptr16":
                lines.append(f"    ; {table.count} x 16-bit handler pointers")
                for i, pos in enumerate(range(table.start, table.end, 2)):
                    value = read_word(rom, pos)
                    target = lorom_to_file(value) if value >= 0x8000 else None
                    name = labels.get(target, f"${value:04X}") if target is not None else f"${value:04X}"
                    lines.append(f"    .dw {name:<34} ; [{i:02X}] ${value:04X}")
            else:
                vals = ", ".join(f"${v:02X}" for v in rom[table.start:table.end])
                lines.append(f"    .db {vals:<39} ; typed separator data")
            lines.append("")
            off = table.end
            continue
        if off in labels:
            lines.append(f"{labels[off]}:")
        insn = insns.get(off)
        if insn:
            mx = ("m8" if insn.m8 else "m16") + "/" + ("x8" if insn.x8 else "x16")
            operand = insn.operand
            op = rom[off]
            _mn, mode = OP[op]
            target = direct_target(rom, off, mode, insn.size)
            if target in labels and insn.mnemonic not in ("BRKCALL", "COPCALL"):
                operand = labels[target]
            lines.append(
                f"    {insn.mnemonic:<8} {operand:<34} ; ${file_to_lorom(off):06X} "
                f"[{insn.raw}] {mx}")
            off += insn.size
        else:
            # Unreached bytes are kept byte-exact.  They are predominantly
            # inline macro payloads or local lookup data and remain visible for
            # audit instead of being guessed as instructions.
            start = off
            chunk = []
            while (off < CORE_END and off not in insns and off not in labels
                   and off not in table_at and len(chunk) < 8):
                chunk.append(rom[off])
                off += 1
            if not chunk:  # a label on an otherwise unclassified byte
                chunk.append(rom[off])
                off += 1
            vals = ", ".join(f"${v:02X}" for v in chunk)
            lines.append(f"    .db {vals:<39} ; ${file_to_lorom(start):06X} unclassified")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default="v000")
    args = ap.parse_args()
    rom = load_rom()
    insns, seeds, conflicts = analyse(rom)
    labels = make_labels(insns, seeds, rom)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    asm_path = OUT_DIR / f"scenario_engine_{args.version}.asm"
    map_path = OUT_DIR / f"scenario_engine_map_{args.version}.json"
    asm_path.write_text(emit_listing(rom, insns, labels), encoding="utf-8")
    classified = set()
    for insn in insns.values():
        classified.update(range(max(insn.addr, CORE_START),
                                min(insn.addr + insn.size, CORE_END)))
    for table in TABLES:
        classified.update(range(table.start, table.end))
    total = CORE_END - CORE_START
    report = {
        "version": args.version,
        "range": {"start": "$00:9533", "end_exclusive": "$00:B51C", "bytes": total},
        "range_sha256": hashlib.sha256(rom[CORE_START:CORE_END]).hexdigest(),
        "instruction_count": len(insns),
        "classified_bytes": len(classified),
        "unclassified_bytes": total - len(classified),
        "coverage": round(len(classified) / total, 6),
        "conflicts": conflicts,
        "tables": [asdict(t) for t in TABLES],
        "labels": {f"${file_to_lorom(k):06X}": v for k, v in sorted(labels.items())
                   if CORE_START <= k < CORE_END},
    }
    map_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {asm_path}")
    print(f"wrote {map_path}")
    print(f"coverage {report['classified_bytes']}/{total} ({report['coverage']:.2%}), "
          f"conflicts={len(conflicts)}")


if __name__ == "__main__":
    main()

"""Recover the scenario -> 65816 -> SPC700 audio command ABI.

This focuses on the commands used directly by scenario tokens.  It also
decomposes the $01:BBCB logical-sound table and records the exact fixed-point
ramp and per-sound volume/pan state used by the SPC driver.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from romlib import load_rom, lorom_to_file
from spc_upload_sim import rebuild_aram


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "scenario" / "disasm" / "audio_command_abi_v000.json"
BBCB = lorom_to_file(0x01BBCB)
BBCB_COUNT = 0xF8


def expect_rom(rom: bytes, address: int, expected_hex: str) -> None:
    expected = bytes.fromhex(expected_hex)
    off = lorom_to_file(address)
    actual = rom[off:off + len(expected)]
    if actual != expected:
        raise AssertionError(
            f"ROM signature mismatch at ${address >> 16:02X}:{address & 0xFFFF:04X}: "
            f"{actual.hex(' ')} != {expected.hex(' ')}"
        )


def expect_aram(aram: bytes, address: int, expected_hex: str) -> None:
    expected = bytes.fromhex(expected_hex)
    actual = aram[address:address + len(expected)]
    if actual != expected:
        raise AssertionError(
            f"ARAM signature mismatch at ${address:04X}: "
            f"{actual.hex(' ')} != {expected.hex(' ')}"
        )


def analyze() -> dict:
    rom = load_rom()
    aram, entry, _blocks, _end = rebuild_aram(rom)

    # Scenario handlers and the two-packet CPU/APU transport used by $1049/A.
    expect_rom(rom, 0x00AF62, "0b 02 02 05 00 05")
    expect_rom(rom, 0x00AF85, "0b 02 02 0a 00 05")
    expect_rom(rom, 0x00AFA8, "0b 02 02 06 00 07")
    expect_rom(rom, 0x00AFC0, "0b 02 02 06 00 07")
    expect_rom(rom, 0x00AFDD, "0b 02 02 08 00 05")
    expect_rom(rom, 0x00B008, "0b 02 02 04 00 03")
    expect_rom(rom, 0x00E57B, "20 d7 e7 bd 10 1e 29 3f 00 20 bf e7")
    expect_rom(rom, 0x00E5AB, "20 d7 e7 bd 50 1e 20 bf e7 bd 70 1e 20 c7 e7")

    # APU fade-in, fade-out, three-argument override, and volume renderer.
    expect_aram(aram, 0x0D1E, "e5 f7 00 c4 b1 e5 f6 00")
    expect_aram(aram, 0x0D9E, "e5 f7 00 c4 b1 e5 f6 00")
    expect_aram(aram, 0x0ECA, "e5 f6 00 3f ec 12 3f c3 22 cb b1 3f c6 11")
    expect_aram(aram, 0x1162, "40 eb b1 30 3c f6 bf 03 f0 37")
    expect_aram(aram, 0x1D75, "fb 28 f4 29 3f 0f 1d")
    expect_aram(aram, 0x1D99, "f4 3c f0 1b")
    expect_aram(aram, 0x2141, "f5 d7 03 d0 01 6f c4 a0")

    mappings = []
    for logical_id in range(BBCB_COUNT):
        raw = int.from_bytes(rom[BBCB + logical_id * 2:BBCB + logical_id * 2 + 2], "little")
        mappings.append({
            "logical_id": f"${logical_id:02X}",
            "raw_word": f"${raw:04X}",
            "sound_record_id": f"${raw & 0xFF:02X}",
            "control_program_id": f"${(raw >> 8) & 0x7F:02X}",
            "scenario_sync_bit": bool(raw & 0x8000),
        })

    scenario_commands = [
        {
            "token": "$1040", "arguments": ["control_program_id"],
            "path": "$AFDD -> CPU $08 -> APU $05 ($0DC9)",
            "semantics": "apply a control program to the logical sound ID retained in current $15D8; IDs $00-$14 select E0 partial-range branches",
        },
        {
            "token": "$1047", "arguments": ["control_program_id", "logical_sound_id"],
            "path": "$AFDD -> CPU $08 -> APU $05 ($0DC9)",
            "semantics": "apply a control program to the explicitly supplied active sound; IDs $00-$14 select E0 partial-range branches",
        },
        {
            "token": "$1041", "arguments": ["logical_sound_id"],
            "path": "$AF26 -> CPU $04 -> APU $0C ($0E4E)",
            "semantics": "ordinary tracked play; $BBCB supplies sound record, control program, and scenario sync bit",
        },
        {
            "token": "$1042", "arguments": ["logical_sound_id"],
            "path": "$AF44 -> CPU $09 -> APU $02 ($0D0A)",
            "semantics": "immediately stop the mapped active sound and remove scenario tracking",
        },
        {
            "token": "$1043", "arguments": ["fade_rate", "logical_sound_id"],
            "path": "$AF62 -> CPU $05 -> APU $03 ($0D1E)",
            "semantics": "start mapped sound with scalar $03A7=0 and positive fade rate; ramp to $80",
        },
        {
            "token": "$1044", "arguments": ["fade_rate", "logical_sound_id"],
            "path": "$AF85 -> CPU $0A -> APU $04 ($0D9E)",
            "semantics": "set negative fade rate on active sound; stop it when scalar reaches zero",
        },
        {
            "token": "$1048", "arguments": ["control_program_id", "logical_sound_id"],
            "path": "$B008 -> CPU $04 -> APU $0C ($0E4E)",
            "semantics": "ordinary play with an explicit control-program byte replacing the high byte from $BBCB",
        },
        {
            "token": "$1049/$104A", "arguments": ["volume", "pan", "logical_sound_id"],
            "path": "$AFC0/$AFA8 -> CPU $06 -> APU $0D ($0ECA), two mailbox packets",
            "semantics": "start/find sound, then set every channel in its group to volume and signed pan; $1049 also updates tracking",
            "sentinels": {"volume": "$7F = unchanged", "pan": "$80 = unchanged"},
        },
        {
            "token": "$1046", "arguments": ["logical_sound_id"],
            "path": "$B049 -> CPU $0D -> APU $09 ($0E1E)",
            "semantics": "read and clear the sound slot's $03EF sequence-marker counter; the CPU waits for mailbox completion",
            "marker_source": "sequence event $E1 increments $03EF modulo $80 at APU $1951",
        },
    ]

    return {
        "source": {
            "logical_sound_table": "$01:BBCB, 248 little-endian words",
            "scenario_sound_handlers": "$00:AF26-$00:B090",
            "cpu_dispatcher": "$00:E909",
            "cpu_queue_consumer": "$00:E177",
            "apu_dispatcher": "$0BD9",
            "aram_boot_entry": f"${entry:04X}",
        },
        "logical_sound_word": {
            "bits_0_7": "SPC sound-record ID (one of the 195 sequence records)",
            "bits_8_14": "sound control-program ID used by ordinary play",
            "bit_15": "scenario completion/tracking policy bit used by $00:A9F7",
        },
        "scenario_commands": scenario_commands,
        "mailbox_for_1049_104a": {
            "first_packet": {"$2141/F5": "$0D command", "$2142/F6": "sound record ID", "$2143/F7": "unused by APU handler"},
            "second_packet": {"$2141/F5": "volume", "$2142/F6": "pan"},
            "apu_group_match": "$02A3[channel] == active sound slot selected by $22C3",
            "volume_destination": "$29+channel; default $80; multiplied into DSP left/right volume at $1D75",
            "pan_destination": "$3C+channel; signed; attenuates one side at $1D99-$1DB7",
        },
        "fade_ramp": {
            "rate_state": "$03D7[sound slot] signed byte",
            "fraction_state": "$03DF[sound slot]",
            "current_scalar": "$03A7[sound slot], range $00-$80",
            "renderer_use": "scalar is multiplied into both DSP voice-volume outputs at $1D82-$1D91",
            "ordinary_delta_per_sound_step": "abs(rate) * 8 / 256 = abs(rate) / 32 scalar units",
            "ordinary_full_range_steps": "128 / (abs(rate)/32) = 4096/abs(rate)",
            "special_rate_7f": "16 scalar units per sound step, so full range takes 8 sound steps",
            "sound_step_frequency": "0.8 * the sound record's tempo byte Hz (Timer0 is 200 Hz; threshold is $FA)",
            "fade_in_terminal": "$80; rate cleared",
            "fade_out_terminal": "$00; rate cleared; sound stopped when stop-on-zero flag is set",
        },
        "volume_pan": {
            "volume": "$00-$FF multiplier with engine default $80; $7F is only a command-$0D unchanged sentinel",
            "pan": "signed 8-bit offset; zero=center, negative/positive attenuate opposite sides, magnitude saturates at $7F",
            "pan_unchanged_sentinel": "$80",
        },
        "logical_sound_mappings": mappings,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=OUT)
    args = parser.parse_args()
    result = analyze()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(args.output)
    print(f"logical sound mappings={len(result['logical_sound_mappings'])}")


if __name__ == "__main__":
    main()

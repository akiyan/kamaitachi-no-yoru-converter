"""Decompress Kamaitachi background resources directly from ``original.smc``.

This is a clean Python transcription of the game routines documented at
$02:9ABD-$02:9EC5.  It deliberately exposes numeric IDs and ROM pointers;
human-facing scene names belong in a later cataloguing pass.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from romlib import load_rom, lorom_to_file


GFX_PTR_LIST = 0x128000
GFX_PTR_COUNT = 0x82
GFX_PTR_ENTRY_SIZE = 9
TILEMAP_WIDTH = 0x20
TILEMAP_HEIGHT = 0x1C
TILEMAP_ENTRIES = TILEMAP_WIDTH * TILEMAP_HEIGHT
SPECIAL_SECOND_TILEMAP = 0x46C1B8


@dataclass
class Reader:
    data: bytes
    pos: int

    def u8(self) -> int:
        value = self.data[self.pos]
        self.pos += 1
        return value


def read_u24le(data: bytes, offset: int) -> int:
    return data[offset] | data[offset + 1] << 8 | data[offset + 2] << 16


def gfx_pointers(rom: bytes, gfx_id: int) -> tuple[int, int, int]:
    if not 0 <= gfx_id < GFX_PTR_COUNT:
        raise ValueError(f"gfx ID out of range: {gfx_id}")
    offset = GFX_PTR_LIST + gfx_id * GFX_PTR_ENTRY_SIZE
    return tuple(read_u24le(rom, offset + i * 3) for i in range(3))  # type: ignore[return-value]


class TilesetDecoder:
    """Direct transcription of the $02:8DAA background-tile decoder."""

    TILE_SIZE = 0x20
    BP_OFFSETS = (0, 1, 0x10, 0x11)

    def __init__(self, rom: bytes, pointer: int):
        self.reader = Reader(rom, lorom_to_file(pointer))
        self.output = bytearray(self.TILE_SIZE * 0x400)
        self.tile_start = self.TILE_SIZE  # tile 0 is implicitly blank
        self.bp_raw = [0, 0, 0]
        self.groups = [[0] * 8 for _ in range(3)]
        self.bit_positions: list[int] = []
        self.bitmask_mode = ""
        self.bitmask_flags = 0

    @staticmethod
    def base_index(index: int) -> int:
        special = {1: 4, 2: 5, 9: 6, 10: 7}
        if index in special:
            return special[index]
        if index >= 0x0D and not index & 1:
            return index - 1
        return index

    def fill(self, bitplane: int, value: int) -> None:
        for row in range(8):
            self.output[self.tile_start + bitplane + row * 2] = value & 0xFF

    def raw_bitplane(self, bitplane: int) -> None:
        for row in range(8):
            self.output[self.tile_start + bitplane + row * 2] = self.reader.u8()

    def spot_changes(self, bitplane: int) -> None:
        position = self.tile_start + bitplane
        flags = self.reader.u8()
        while True:
            flag = flags & 0x80
            flags = (flags << 1) & 0xFF
            if flags == 0:
                break
            if flag:
                self.output[position] = self.reader.u8()
            position += 2
        self.output[position] = self.reader.u8()

    @staticmethod
    def combination(index: int) -> tuple[str, bool]:
        invert = index in {
            0x11, 0x15, 0x25, 0x1D, 0x2D, 0x39, 0x43,
            0x1F, 0x2F, 0x3B, 0x45, 0x21, 0x31, 0x3D,
        }
        operations = {
            0x0F: "copy0", 0x11: "copy0", 0x13: "copy1", 0x15: "copy1",
            0x23: "copy2", 0x25: "copy2",
            0x17: "or01", 0x1D: "or01", 0x27: "or02", 0x2D: "or02",
            0x33: "or12", 0x39: "or12", 0x3F: "or012", 0x43: "or012",
            0x19: "and01", 0x1F: "and01", 0x29: "and02", 0x2F: "and02",
            0x35: "and12", 0x3B: "and12", 0x41: "and012", 0x45: "and012",
            0x1B: "xor01", 0x21: "xor01", 0x2B: "xor02", 0x31: "xor02",
            0x37: "xor12", 0x3D: "xor12",
        }
        return operations[index], invert

    def combine(self, index: int, dest: int) -> None:
        operation, invert = self.combination(index)
        for row in range(8):
            base = self.tile_start + row * 2
            a, b, c = (self.output[base + x] for x in (0, 1, 0x10))
            values = {
                "copy0": a, "copy1": b, "copy2": c,
                "or01": a | b, "or02": a | c, "or12": b | c,
                "or012": a | b | c,
                "and01": a & b, "and02": a & c, "and12": b & c,
                "and012": a & b & c,
                "xor01": a ^ b, "xor02": a ^ c, "xor12": b ^ c,
            }
            value = values[operation]
            self.output[base + dest] = (value ^ (0xFF if invert else 0)) & 0xFF

    def run_bitplane(self, encoded_index: int, bitplane: int) -> None:
        index = self.base_index(encoded_index)
        do_spot = index != encoded_index
        if index >= 0x0F:
            self.combine(index, bitplane)
        elif index == 0:
            self.raw_bitplane(bitplane)
        elif index == 3:
            flags = self.reader.u8()
            value = 0
            for row in range(8):
                if flags & 0x80:
                    value = self.reader.u8()
                self.output[self.tile_start + bitplane + row * 2] = value
                flags = (flags << 1) & 0xFF
        elif index == 4:
            self.fill(bitplane, 0)
        elif index == 5:
            self.fill(bitplane, 0xFF)
        elif index == 6:
            self.fill(bitplane, self.reader.u8())
        elif index == 7:
            values = (self.reader.u8(), self.reader.u8())
            for row in range(8):
                self.output[self.tile_start + bitplane + row * 2] = values[row & 1]
        elif index == 8:
            values = [self.reader.u8() for _ in range(4)]
            for row in range(8):
                self.output[self.tile_start + bitplane + row * 2] = values[row & 3]
        elif index == 0x0B:
            indices = self.reader.u8() << 8 | self.reader.u8()
            count = 4
            if indices & 3:
                count = 3
                indices &= ~3
            values = [self.reader.u8() for _ in range(count)]
            for row in range(8):
                self.output[self.tile_start + bitplane + row * 2] = values[indices & 3]
                indices >>= 2
        elif index == 0x0C:
            index_bytes = [0] * 4
            for i in range(3, -1, -1):
                index_bytes[i] = self.reader.u8()
            a, b = self.reader.u8(), self.reader.u8()
            nibbles = (a >> 4, a & 15, b >> 4, b & 15)
            for row in range(8):
                pair = index_bytes[row >> 1] & 15
                index_bytes[row >> 1] >>= 4
                value = nibbles[pair & 3] << 4 | nibbles[(pair >> 2) & 3]
                self.output[self.tile_start + bitplane + row * 2] = value
        elif index == 0x0D:
            flags, low = self.reader.u8(), self.reader.u8()
            reverse = bool(flags & 0x80)
            source_bp = self.BP_OFFSETS[(flags >> 2) & 3]
            tile = low | (flags & 3) << 8
            source = tile * self.TILE_SIZE + source_bp + (14 if reverse else 0)
            step = -2 if reverse else 2
            for row in range(8):
                self.output[self.tile_start + bitplane + row * 2] = self.output[source]
                source += step
        else:
            raise ValueError(f"unrecognized bitplane operation ${index:02X}")
        if do_spot:
            self.spot_changes(bitplane)

    def run_bitplane_set(self, index0: int) -> None:
        indices = (
            index0,
            (self.bp_raw[1] >> 3) & 0x1F,
            self.bp_raw[0] & 0x3F,
            self.bp_raw[2] >> 1,
        )
        for index, bitplane in zip(indices, self.BP_OFFSETS):
            self.run_bitplane(index, bitplane)

    def rotate_and_run(self) -> None:
        bit = self.bp_raw[2] >> 7
        self.bp_raw[2] = (self.bp_raw[2] << 1) & 0xFF
        self.run_bitplane_set(((self.bp_raw[1] << 1) | bit) & 0x0F)

    def explicit_bitplanes(self, command: int) -> None:
        self.bp_raw[0] = command
        self.bp_raw[1] = self.reader.u8()
        if command & 0x40:
            fill_index = 4 if not self.bp_raw[1] & 4 else 5
            self.bp_raw[2] = fill_index << 1
            self.run_bitplane_set(self.bp_raw[1] & 3)
        else:
            self.bp_raw[2] = self.reader.u8()
            self.rotate_and_run()

    def raw_tile(self) -> None:
        self.output[self.tile_start:self.tile_start + self.TILE_SIZE] = bytes(
            self.reader.u8() for _ in range(self.TILE_SIZE)
        )

    def read_group_raw(self, group: int) -> None:
        self.groups[group] = [self.reader.u8() for _ in range(8)]

    def read_group_rle(self, group: int) -> None:
        flags = self.reader.u8()
        value = 0
        for i in range(8):
            if flags & 0x80:
                value = self.reader.u8()
            self.groups[group][i] = value
            flags = (flags << 1) & 0xFF

    def read_group_bytes(self, group: int) -> None:
        indices = self.reader.u8() << 8 | self.reader.u8()
        count = 4
        if indices & 3:
            count = 3
            indices &= ~3
        values = [self.reader.u8() for _ in range(count)]
        for i in range(8):
            self.groups[group][i] = values[indices & 3]
            indices >>= 2

    def read_group_nibbles(self, group: int) -> None:
        index_bytes = [0] * 4
        for i in range(3, -1, -1):
            index_bytes[i] = self.reader.u8()
        a, b = self.reader.u8(), self.reader.u8()
        nibbles = (a >> 4, a & 15, b >> 4, b & 15)
        byte_index = 0
        high_half = False
        for row in range(8):
            packed = index_bytes[byte_index]
            value = nibbles[packed & 3] << 4 | nibbles[(packed >> 2) & 3]
            self.groups[group][row] = value
            if not high_half:
                high_half = True
                index_bytes[byte_index] >>= 4
            else:
                high_half = False
                byte_index += 1

    def read_group(self, group: int) -> None:
        if self.bitmask_mode == "rle":
            self.read_group_rle(group)
        elif self.bitmask_mode == "bytes":
            self.read_group_bytes(group)
        elif self.bitmask_mode == "nibbles":
            self.read_group_nibbles(group)
        else:
            raise AssertionError(self.bitmask_mode)

    def one_shared_bitmask(self, command: int) -> None:
        cases = self.reader.u8()
        if not command & 0x20:
            self.read_group_raw(0)
        else:
            mode = (command >> 3) & 3
            self.bitmask_mode = {1: "rle", 2: "bytes", 3: "nibbles"}[mode]
            self.read_group(0)
        for row in range(8):
            for bp, offset in enumerate(self.BP_OFFSETS):
                case = cases >> (bp * 2) & 3
                value = (0, self.groups[0][row], self.groups[0][row] ^ 0xFF, 0xFF)[case]
                self.output[self.tile_start + row * 2 + offset] = value

    def metadata_bitplanes(self, command: int) -> None:
        column = (command >> 4) & 3
        self.bp_raw = [self.bp_metadata[column + 4 * row] for row in range(3)]
        self.rotate_and_run()

    def existing_tile_new_rows(self, command: int) -> None:
        tile = self.reader.u8() | (command & 0x30) << 4
        source = tile * self.TILE_SIZE
        flags = self.reader.u8()
        for row in range(8):
            dest_row = self.tile_start + row * 2
            src_row = source + row * 2
            if flags & 0x80:
                for offset in self.BP_OFFSETS:
                    self.output[dest_row + offset] = self.reader.u8()
            else:
                for offset in self.BP_OFFSETS:
                    self.output[dest_row + offset] = self.output[src_row + offset]
            flags = (flags << 1) & 0xFF

    def bit_position_flags(self, command: int) -> int:
        if command & 1:
            packed = self.reader.u8()
            upper, lower = packed >> 4, packed & 15
            byte0 = self.bit_position_metadata[upper - 1] if upper else 0
            byte1 = self.bit_position_metadata[lower - 1] if lower else packed
        else:
            byte0, byte1 = self.reader.u8(), self.reader.u8()
        return byte0 | byte1 << 8

    def grouped_bitmasks(self, mode: str, command: int) -> None:
        self.bitmask_mode = mode
        self.bitmask_flags = (command << 2) & 0xFF
        flags = self.bit_position_flags(command)
        self.output[self.tile_start:self.tile_start + self.TILE_SIZE] = bytes(self.TILE_SIZE)
        self.bit_positions = [position for position in range(16) if flags & (0x8000 >> position)]
        if len(self.bit_positions) > 8:
            raise ValueError("bit-position list has more than eight entries")
        group_count = 3 if len(self.bit_positions) >= 5 else 2
        for group in range(group_count):
            compressed = self.bitmask_flags & 0x80
            self.bitmask_flags = (self.bitmask_flags << 1) & 0xFF
            if compressed:
                self.read_group(group)
            else:
                self.read_group_raw(group)
        for list_index, bit_position in enumerate(self.bit_positions):
            combined = []
            for row in range(8):
                g0 = self.groups[0][row] ^ (0 if list_index & 1 else 0xFF)
                g1 = self.groups[1][row] ^ (0 if list_index & 2 else 0xFF)
                g2 = self.groups[2][row] ^ (0 if list_index & 4 else 0xFF) if group_count == 3 else 0xFF
                combined.append(g0 & g1 & g2)
            for row, value in enumerate(combined):
                for bp, offset in enumerate(self.BP_OFFSETS):
                    if bit_position & 1 << bp:
                        self.output[self.tile_start + row * 2 + offset] |= value

    def existing_tile_new_bitplanes(self, command: int) -> None:
        modify = (command << 2) & 0xF0
        tile = (command & 3) << 8 | self.reader.u8()
        source = tile * self.TILE_SIZE & 0xFFFF
        self.output[self.tile_start:self.tile_start + self.TILE_SIZE] = self.output[source:source + self.TILE_SIZE]
        flags = []
        for _ in range(4):
            flags.append(self.reader.u8() if modify & 0x80 else 0)
            modify = (modify << 1) & 0xFF
        for bp, offset in enumerate(self.BP_OFFSETS):
            row = 0
            while flags[bp]:
                replace = flags[bp] & 0x80
                flags[bp] = (flags[bp] << 1) & 0xFF
                if replace:
                    self.output[self.tile_start + row * 2 + offset] = self.reader.u8()
                row += 1

    def low_command(self, command: int) -> None:
        operation = command & 7
        if operation == 0:
            if not ((command >> 3) & 3):
                self.raw_tile()
            else:
                self.one_shared_bitmask(command)
        elif operation == 1:
            if command & 8:
                self.existing_tile_new_rows(command)
            else:
                self.metadata_bitplanes(command)
        else:
            mode = ("rle", "rle", "bytes", "bytes", "nibbles", "nibbles")[operation - 2]
            self.grouped_bitmasks(mode, command)

    def decode(self) -> tuple[bytes, dict[str, int]]:
        start = self.reader.pos
        self.bp_metadata = [self.reader.u8() for _ in range(12)]
        self.bit_position_metadata = [self.reader.u8() for _ in range(15)]
        tile_count = 1
        while True:
            command = self.reader.u8()
            if command == 0:
                break
            if command & 0x80:
                self.explicit_bitplanes(command)
            elif command & 0x40:
                self.existing_tile_new_bitplanes(command)
            else:
                self.low_command(command)
            self.tile_start += self.TILE_SIZE
            tile_count += 1
            if tile_count > 0x400:
                raise ValueError("tileset exceeds 1024 tiles")
        return bytes(self.output[:self.tile_start]), {
            "source_offset": start,
            "source_bytes_consumed": self.reader.pos - start,
            "tile_count": tile_count,
        }


def decompress_tileset(rom: bytes, gfx_id: int) -> tuple[int, bytes, dict[str, int]]:
    pointer = gfx_pointers(rom, gfx_id)[2]
    data, metadata = TilesetDecoder(rom, pointer).decode()
    return pointer, data, metadata


class TilemapDecoder:
    def __init__(self, rom: bytes, pointer: int):
        self.reader = Reader(rom, lorom_to_file(pointer))
        self.low = [0] * TILEMAP_ENTRIES
        self.high = [0] * TILEMAP_ENTRIES
        self.two_bit_buffer = 0
        self.two_bit_values_left = 0
        self.palette_buffer = [0, 0, 0]
        self.palette_values_left = 0

    def two_bits(self) -> int:
        self.two_bit_values_left -= 1
        if self.two_bit_values_left < 0:
            self.two_bit_buffer = self.reader.u8()
            self.two_bit_values_left = 3
        value = self.two_bit_buffer & 0xC0
        self.two_bit_buffer = (self.two_bit_buffer << 2) & 0xFF
        return value

    def palette(self) -> int:
        self.palette_values_left -= 1
        if self.palette_values_left < 0:
            self.palette_values_left = 7
            self.palette_buffer = [self.reader.u8() for _ in range(3)]
        bit_pos = self.palette_values_left
        value = sum(
            1 << plane
            for plane in range(3)
            if self.palette_buffer[plane] & (1 << bit_pos)
        )
        return value << 2

    def low_bytes(self, uncompressed: bool) -> None:
        if uncompressed:
            self.low[:] = [self.reader.u8() for _ in range(TILEMAP_ENTRIES)]
            return
        done = 0
        current = 1
        while done < TILEMAP_ENTRIES:
            command = self.reader.u8()
            group = command >> 6
            if group == 0:
                count = command + 2
                for _ in range(min(count, TILEMAP_ENTRIES - done)):
                    self.low[done] = current
                    done += 1
                current = (current + 1) & 0xFF
            elif group == 1:
                count = command & 0x3F
                if count == 0x3F:
                    count = self.reader.u8()
                count += 1
                for _ in range(min(count, TILEMAP_ENTRIES - done)):
                    self.low[done] = current
                    current = (current + 1) & 0xFF
                    done += 1
            elif command < 0xA0:
                count = (command & 0x1F) + 1
                for _ in range(min(count, TILEMAP_ENTRIES - done)):
                    self.low[done] = self.low[done - TILEMAP_WIDTH]
                    done += 1
            elif command < 0xC0:
                count = (command & 0x1F) + 1
                value = self.low[done - 1]
                for _ in range(min(count, TILEMAP_ENTRIES - done)):
                    self.low[done] = value
                    done += 1
            elif command < 0xE0:
                count = command & 0x1F
                if command == 0xDF:
                    count = self.reader.u8() - 1
                count += 2
                value = self.reader.u8()
                for _ in range(min(count, TILEMAP_ENTRIES - done)):
                    self.low[done] = value
                    done += 1
            else:
                count = (command & 0x1F) + 1
                # The original routine consumes excess literals after filling
                # the output (used by gfx ID 01).
                for _ in range(count):
                    value = self.reader.u8()
                    if done < TILEMAP_ENTRIES:
                        self.low[done] = value
                        done += 1

    def tile_id_high_bits(self, uncompressed: bool) -> None:
        self.two_bit_buffer = 0
        self.two_bit_values_left = 0
        if uncompressed:
            for i in range(TILEMAP_ENTRIES):
                self.high[i] = self.two_bits() >> 6
            return
        done = 0
        while done < TILEMAP_ENTRIES:
            command = self.reader.u8()
            group = command >> 6
            if group == 0:
                count = command
                if count == 0x3F:
                    count = self.reader.u8()
                done += count + 1
            elif group == 1:
                if command & 0x20:
                    count = (command & 0x1F) + 9
                    value = self.two_bits() >> 6
                else:
                    count = (command & 7) + 1
                    value = command >> 3
                if done < TILEMAP_ENTRIES:
                    self.high[done] = value & 3
                    done += 1
                done += min(count, TILEMAP_ENTRIES - done)
            elif group == 2:
                if command & 0x20:
                    count = (command & 0x1F) + 10
                    value = self.two_bits() >> 6
                else:
                    count = (command & 7) + 2
                    value = command >> 3
                for _ in range(min(count, TILEMAP_ENTRIES - done)):
                    self.high[done] = value & 3
                    done += 1
            else:
                count = command & 0x0F
                self.high[done] = (command >> 4) & 3
                done += 1
                for _ in range(count):
                    value = self.two_bits() >> 6
                    if done < TILEMAP_ENTRIES:
                        self.high[done] = value
                        done += 1

    def palette_or_flip(self, uncompressed: bool, palettes: bool) -> None:
        self.palette_values_left = 0
        self.two_bit_buffer = 0
        self.two_bit_values_left = 0
        next_value = self.palette if palettes else self.two_bits
        mask = 0x1C if palettes else 0xC0
        if uncompressed:
            for i in range(TILEMAP_ENTRIES):
                self.high[i] |= next_value()
            return

        done = 0
        while done < TILEMAP_ENTRIES:
            command = self.reader.u8()
            top4 = command >> 4
            top3 = command >> 5
            top2 = command >> 6
            if top2 == 0:
                count = command
                if count == 0x3F:
                    count = self.reader.u8()
                done += count + 1
            elif top4 == 4:
                skip = (command & 0x0F) + 1
                self.high[done] |= self.high[done - TILEMAP_WIDTH] & mask
                done += skip + 1
            elif top3 == 3:
                if palettes:
                    skip = (command & 3) + 1
                    value = command & 0x1C
                else:
                    skip = (command & 7) + 1
                    value = (command << 3) & 0xC0
                self.high[done] |= value
                done += skip + 1
            elif top4 == 0xA:
                skip = (command & 0x0F) + 1 + (4 if palettes else 8)
                self.high[done] |= next_value()
                done += skip + 1
            elif top4 == 5:
                count = (command & 0x0F) + 1
                value = self.high[done - TILEMAP_WIDTH] & mask
                for _ in range(min(count, TILEMAP_ENTRIES - done)):
                    self.high[done] |= value
                    done += 1
            elif top3 == 4:
                if palettes:
                    count = (command & 3) + 2
                    value = command & 0x1C
                else:
                    count = (command & 7) + 2
                    value = (command << 3) & 0xC0
                for _ in range(min(count, TILEMAP_ENTRIES - done)):
                    self.high[done] |= value
                    done += 1
            elif top4 == 0xB:
                count = (command & 0x0F) + 1 + (5 if palettes else 9)
                value = next_value()
                for _ in range(min(count, TILEMAP_ENTRIES - done)):
                    self.high[done] |= value
                    done += 1
            elif top2 == 3:
                if palettes:
                    value = (command >> 1) & 0x1C
                    count = command & 7
                else:
                    value = (command << 2) & 0xC0
                    count = command & 0x0F
                self.high[done] |= value
                done += 1
                for _ in range(count):
                    value = next_value()
                    if done < TILEMAP_ENTRIES:
                        self.high[done] |= value
                        done += 1
            else:  # pragma: no cover - all byte values are partitioned above
                raise AssertionError(f"unhandled command {command:02X}")
            done = min(done, TILEMAP_ENTRIES)

    def decode(self) -> tuple[bytes, dict[str, int]]:
        start = self.reader.pos
        flags = self.reader.u8()
        self.low_bytes(not flags & 0x01)
        self.tile_id_high_bits(not flags & 0x02)
        self.palette_or_flip(not flags & 0x04, True)
        for i in range(TILEMAP_WIDTH, TILEMAP_ENTRIES):
            self.high[i] ^= self.high[i - TILEMAP_WIDTH]
        self.palette_or_flip(not flags & 0x08, False)
        output = bytearray(TILEMAP_ENTRIES * 2)
        for i, (low, high) in enumerate(zip(self.low, self.high)):
            output[i * 2] = low
            output[i * 2 + 1] = high
        return bytes(output), {
            "flags": flags,
            "source_offset": start,
            "source_bytes_consumed": self.reader.pos - start,
        }


def tilemap_pointers(rom: bytes, gfx_id: int) -> list[int]:
    pointer = gfx_pointers(rom, gfx_id)[1]
    if pointer & 0x8000:
        return [pointer]
    # The game treats the sole low-half pointer as a two-block resource.  Its
    # first block has a fixed address; OR $8000 selects the second block.
    return [pointer | 0x8000, SPECIAL_SECOND_TILEMAP]


def decompress_tilemaps(rom: bytes, gfx_id: int) -> list[tuple[int, bytes, dict[str, int]]]:
    result = []
    for pointer in tilemap_pointers(rom, gfx_id):
        data, metadata = TilemapDecoder(rom, pointer).decode()
        result.append((pointer, data, metadata))
    return result


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main(progress=None) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rom", type=Path, default=Path("original.smc"))
    parser.add_argument("--out", type=Path, default=Path("out/backgrounds/rom_decompressed_v000"))
    parser.add_argument("--tilemaps-only", action="store_true")
    parser.add_argument("--reference-root", type=Path)
    args = parser.parse_args()

    rom = load_rom(args.rom)
    tilemap_dir = args.out / "tilemaps"
    tilemap_dir.mkdir(parents=True, exist_ok=True)
    records = []
    total = GFX_PTR_COUNT * (1 if args.tilemaps_only else 2)
    if progress:
        progress(0, total)
    for gfx_id in range(GFX_PTR_COUNT):
        for map_index, (pointer, data, metadata) in enumerate(decompress_tilemaps(rom, gfx_id)):
            path = tilemap_dir / f"{gfx_id:02X}_{map_index:02X}_{pointer:06X}.bin"
            path.write_bytes(data)
            records.append({
                "gfx_id": gfx_id,
                "map_index": map_index,
                "pointer": pointer,
                "output": str(path),
                "output_bytes": len(data),
                "sha256": sha256(data),
                **metadata,
            })
        if progress:
            progress(gfx_id + 1, total)
    tileset_records = []
    if not args.tilemaps_only:
        tileset_dir = args.out / "tilesets"
        tileset_dir.mkdir(parents=True, exist_ok=True)
        for gfx_id in range(GFX_PTR_COUNT):
            pointer, data, metadata = decompress_tileset(rom, gfx_id)
            path = tileset_dir / f"{gfx_id:02X}_{pointer:06X}.bin"
            path.write_bytes(data)
            tileset_records.append({
                "gfx_id": gfx_id,
                "pointer": pointer,
                "output": str(path),
                "output_bytes": len(data),
                "sha256": sha256(data),
                **metadata,
            })
            if progress:
                progress(GFX_PTR_COUNT + gfx_id + 1, total)

    manifest = {
        "format_version": 0,
        "rom": str(args.rom),
        "gfx_records": GFX_PTR_COUNT,
        "tilemaps": len(records),
        "tilesets": len(tileset_records),
        "tilemap_records": records,
        "tileset_records": tileset_records,
    }
    if args.reference_root:
        mismatches = []
        for record in records:
            candidates = sorted((args.reference_root / "decompressed tilemaps").glob(
                f"{record['gfx_id']:02X} *combined tilemap.bin"
            ))
            reference = candidates[record["map_index"]]
            if Path(record["output"]).read_bytes() != reference.read_bytes():
                mismatches.append({"output": record["output"], "reference": str(reference)})
        for record in tileset_records:
            reference = args.reference_root / "decompressed tilesets from JP game" / f"decompressed tileset {record['gfx_id']:02X}.bin"
            if Path(record["output"]).read_bytes() != reference.read_bytes():
                mismatches.append({"output": record["output"], "reference": str(reference)})
        manifest["reference_validation"] = {
            "reference_root": str(args.reference_root),
            "files_checked": len(records) + len(tileset_records),
            "mismatches": mismatches,
            "valid": not mismatches,
        }
    manifest_path = args.out / "background_decompression_manifest_v000.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    print(f"wrote {len(records)} tilemaps, {len(tileset_records)} tilesets, and {manifest_path}")


if __name__ == "__main__":
    main()

"""かまいたちの夜 (SFC) ROM 解析用 共通ライブラリ。

ROM は LoROM / 3MB / unheadered。
SNES アドレス $BB:AAAA (AAAA は $8000-$FFFF) と ファイルオフセットの変換を提供する。
"""
from __future__ import annotations
import os

ROM_PATH = os.path.join(os.path.dirname(__file__), "..", "original.smc")
ROM_SIZE = 0x300000  # 3 MB

def load_rom(path: str = ROM_PATH) -> bytes:
    with open(path, "rb") as f:
        data = f.read()
    assert len(data) == ROM_SIZE, f"unexpected ROM size {len(data):#x}"
    return data

# --- LoROM <-> file offset ---------------------------------------------------
def lorom_to_file(addr: int) -> int:
    """$BB:AAAA (AAAA>=0x8000) -> file offset."""
    bank = (addr >> 16) & 0xFF
    lo = addr & 0xFFFF
    if lo < 0x8000:
        raise ValueError(f"LoROM low word must be >=0x8000: {addr:#06x}")
    return (bank * 0x8000) + (lo - 0x8000)

def file_to_lorom(off: int) -> int:
    """file offset -> $BB:AAAA."""
    bank = off // 0x8000
    lo = (off % 0x8000) + 0x8000
    return (bank << 16) | lo

# 弟切草ノートで使われる「RAM address」表記 (例 0x15E401) も結局は標準 LoROM。
# 0x15E401 = $15:E401 -> file 0xAE401。lorom_to_file がそのまま使える。

def rd8(d: bytes, off: int) -> int:
    return d[off]

def rd16(d: bytes, off: int) -> int:
    return d[off] | (d[off + 1] << 8)

def rd24(d: bytes, off: int) -> int:
    return d[off] | (d[off + 1] << 8) | (d[off + 2] << 16)


if __name__ == "__main__":
    rom = load_rom()
    print("ROM loaded:", len(rom), hex(len(rom)))
    # sanity: 内部ヘッダのタイトル
    title = rom[0x7FC0:0x7FD5].decode("ascii", "replace")
    print("title:", repr(title))
    # 往復変換チェック
    for off in (0xAE401, 0xF95A8, 0x141E1, 0x074AC):
        a = file_to_lorom(off)
        assert lorom_to_file(a) == off
        print(f"file {off:#08x} <-> LoROM ${a>>16:02X}:{a&0xFFFF:04X}")

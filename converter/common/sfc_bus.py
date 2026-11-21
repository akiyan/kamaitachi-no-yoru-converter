#!/usr/bin/env python3
"""The parts of the SFC bus that the boot logo touches, for cpu65816.CPU.

WRAM, LoROM, the PPU ports for VRAM, CGRAM and OAM, general DMA, the
multiply/divide unit, and the HDMA registers (read back as per-line values
by hdma_lines). Joypads read as released and the auto-read is never busy.
"""

PATTERNS = {0: (0,), 1: (0, 1), 2: (0, 0), 3: (0, 0, 1, 1), 4: (0, 1, 2, 3), 5: (0, 1, 0, 1), 6: (0, 0), 7: (0, 0, 1, 1)}


class Bus:
    def __init__(self, rom):
        if len(rom) % 0x8000 == 512:
            rom = rom[512:]
        self.rom = rom
        self.wram = bytearray(0x20000)
        self.vram = bytearray(0x10000)
        self.cgram = bytearray(512)
        self.oam = bytearray(544)
        self.dma = bytearray(0x80)
        self.ppu = {}
        self.cpu_regs = bytearray(0x20)
        self.vmain = self.vaddr = 0
        self.cgaddr = 0
        self.cglatch = None
        self.oamaddr = 0
        self.oamlatch = 0
        self.wram_port = 0
        self.scroll_prev = 0
        self.scroll = {}
        self.math = bytearray(4)

    # Address decoding -------------------------------------------------------
    def read(self, address):
        bank, offset = address >> 16, address & 0xFFFF
        if bank in (0x7E, 0x7F):
            return self.wram[(bank - 0x7E) << 16 | offset]
        low = bank & 0x7F
        if low < 0x40 and offset < 0x8000:
            if offset < 0x2000:
                return self.wram[offset]
            if 0x4200 <= offset < 0x4220:
                return self.read_cpu(offset)
            if 0x4300 <= offset < 0x4380:
                return self.dma[offset - 0x4300]
            return 0
        if offset >= 0x8000:
            index = low * 0x8000 + offset - 0x8000
            return self.rom[index] if index < len(self.rom) else 0xFF
        return 0

    def write(self, address, value):
        bank, offset = address >> 16, address & 0xFFFF
        if bank in (0x7E, 0x7F):
            self.wram[(bank - 0x7E) << 16 | offset] = value
            return
        low = bank & 0x7F
        if low < 0x40 and offset < 0x8000:
            if offset < 0x2000:
                self.wram[offset] = value
            elif 0x2100 <= offset < 0x2200:
                self.write_ppu(offset, value)
            elif 0x4200 <= offset < 0x4220:
                self.write_cpu(offset, value)
            elif 0x4300 <= offset < 0x4380:
                self.dma[offset - 0x4300] = value

    # PPU ------------------------------------------------------------------
    def vram_address(self):
        a = self.vaddr
        remap = (self.vmain >> 2) & 3
        if remap == 1:
            a = (a & 0xFF00) | ((a & 0x001F) << 3) | ((a >> 5) & 7)
        elif remap == 2:
            a = (a & 0xFE00) | ((a & 0x003F) << 3) | ((a >> 6) & 7)
        elif remap == 3:
            a = (a & 0xFC00) | ((a & 0x007F) << 3) | ((a >> 7) & 7)
        return (a << 1) & 0xFFFF

    def vram_step(self):
        self.vaddr = (self.vaddr + (1, 32, 128, 128)[self.vmain & 3]) & 0x7FFF

    def write_ppu(self, offset, value):
        self.ppu[offset] = value
        if offset == 0x2102:
            self.oamaddr = ((self.oamaddr >> 1) & 0x100 | value) << 1
        elif offset == 0x2103:
            self.oamaddr = (((self.oamaddr >> 1) & 0xFF) | (value & 1) << 8) << 1
        elif offset == 0x2104:
            a = self.oamaddr & 0x3FF
            if a >= 0x200:
                self.oam[0x200 | (a & 0x1F)] = value
            elif a & 1:
                self.oam[a - 1] = self.oamlatch
                self.oam[a] = value
            else:
                self.oamlatch = value
            self.oamaddr = (self.oamaddr + 1) & 0x3FF
        elif offset == 0x2115:
            self.vmain = value
        elif offset == 0x2116:
            self.vaddr = (self.vaddr & 0xFF00) | value
        elif offset == 0x2117:
            self.vaddr = (self.vaddr & 0x00FF) | (value & 0x7F) << 8
        elif offset == 0x2118:
            self.vram[self.vram_address()] = value
            if not self.vmain & 0x80:
                self.vram_step()
        elif offset == 0x2119:
            self.vram[self.vram_address() | 1] = value
            if self.vmain & 0x80:
                self.vram_step()
        elif offset == 0x2121:
            self.cgaddr = value
            self.cglatch = None
        elif offset == 0x2122:
            if self.cglatch is None:
                self.cglatch = value
            else:
                self.cgram[self.cgaddr * 2] = self.cglatch
                self.cgram[self.cgaddr * 2 + 1] = value & 0x7F
                self.cgaddr = (self.cgaddr + 1) & 0xFF
                self.cglatch = None
        elif 0x210D <= offset <= 0x2114:
            previous = self.scroll.get(offset, 0)
            if offset in (0x210D, 0x210F, 0x2111, 0x2113):
                self.scroll[offset] = (value << 8 | (self.scroll_prev & ~7) | ((previous >> 8) & 7)) & 0x3FF
            else:
                self.scroll[offset] = (value << 8 | self.scroll_prev) & 0x3FF
            self.scroll_prev = value
        elif offset == 0x2180:
            self.wram[self.wram_port] = value
            self.wram_port = (self.wram_port + 1) & 0x1FFFF
        elif offset == 0x2181:
            self.wram_port = (self.wram_port & 0x1FF00) | value
        elif offset == 0x2182:
            self.wram_port = (self.wram_port & 0x100FF) | value << 8
        elif offset == 0x2183:
            self.wram_port = (self.wram_port & 0x0FFFF) | (value & 1) << 16

    # CPU registers --------------------------------------------------------
    def read_cpu(self, offset):
        if offset == 0x4210:
            return 0x80
        if offset in (0x4211, 0x4212):
            return 0
        if 0x4214 <= offset <= 0x4217:
            return self.math[offset - 0x4214]
        if 0x4218 <= offset <= 0x421F:
            return 0
        return self.cpu_regs[offset - 0x4200]

    def write_cpu(self, offset, value):
        self.cpu_regs[offset - 0x4200] = value
        if offset == 0x4203:
            product = self.cpu_regs[2] * value
            self.math[2], self.math[3] = product & 0xFF, product >> 8
        elif offset == 0x4206:
            dividend = self.cpu_regs[4] | self.cpu_regs[5] << 8
            quotient, remainder = (dividend // value, dividend % value) if value else (0xFFFF, dividend)
            self.math[:] = bytes((quotient & 0xFF, quotient >> 8, remainder & 0xFF, remainder >> 8))
        elif offset == 0x420B:
            for channel in range(8):
                if value >> channel & 1:
                    self.run_dma(channel)

    def run_dma(self, channel):
        regs = self.dma[channel * 16:channel * 16 + 16]
        control, target = regs[0], regs[1]
        if control & 0x80:
            raise NotImplementedError('B-bus to A-bus DMA')
        source = regs[2] | regs[3] << 8
        bank = regs[4]
        size = (regs[5] | regs[6] << 8) or 0x10000
        pattern = PATTERNS[control & 7]
        step = 0 if control & 0x08 else (-1 if control & 0x10 else 1)
        for i in range(size):
            value = self.read(bank << 16 | source)
            self.write(0x2100 + ((target + pattern[i % len(pattern)]) & 0xFF), value)
            source = (source + step) & 0xFFFF
        base = channel * 16
        self.dma[base + 2], self.dma[base + 3] = source & 0xFF, source >> 8
        self.dma[base + 5] = self.dma[base + 6] = 0

    def hdma_lines(self, channel, lines=224):
        """Values the channel writes at each line (one tuple of bytes per line, None before its first entry)."""
        if not self.cpu_regs[0x0C] >> channel & 1:
            return None
        regs = self.dma[channel * 16:channel * 16 + 16]
        control = regs[0]
        if control & 0x40:
            raise NotImplementedError('Indirect HDMA')
        width = len(PATTERNS[control & 7])
        address = regs[2] | regs[3] << 8
        bank = regs[4]
        result = []
        while len(result) < lines:
            count = self.read(bank << 16 | address)
            address = (address + 1) & 0xFFFF
            if count == 0:
                break
            repeat, n = count & 0x80, count & 0x7F or 0x80
            if repeat:
                for _ in range(n):
                    result.append(tuple(self.read(bank << 16 | ((address + k) & 0xFFFF)) for k in range(width)))
                    address = (address + width) & 0xFFFF
            else:
                data = tuple(self.read(bank << 16 | ((address + k) & 0xFFFF)) for k in range(width))
                address = (address + width) & 0xFFFF
                result.extend([data] * n)
        last = result[-1] if result else None
        return (result + [last] * lines)[:lines]

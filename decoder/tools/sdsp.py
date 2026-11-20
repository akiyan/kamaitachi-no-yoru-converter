"""S-DSP model clocked once per 32 kHz sample, driven by the SPC700 register bus.

It implements the documented hardware stages that the Kamaitachi driver uses:
BRR decoding with the four filters, pitch stepping with PMON, the Gaussian
interpolator, ADSR and GAIN envelopes, KON/KOFF, noise, and the echo FIR with
feedback written to ARAM. Timing is per sample rather than per DSP cycle.
"""
from __future__ import annotations

from snes_dsp import GAUSS

RATES = (30721, 2048, 1536, 1280, 1024, 768, 640, 512, 384, 320, 256, 192, 160, 128, 96, 80,
         64, 48, 40, 32, 24, 20, 16, 12, 10, 8, 6, 5, 4, 3, 2, 1)
OFFSETS = (1,) + tuple((0, 1040, 536)[(i - 1) % 3] for i in range(1, 31)) + (0,)
COUNTER_RANGE = 30720
ATTACK, DECAY, SUSTAIN, RELEASE = range(4)


def clamp16(v):
    return -32768 if v < -32768 else 32767 if v > 32767 else v


def s16(v):
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


def s8(v):
    return v - 256 if v & 0x80 else v


class Voice:
    __slots__ = ('buf', 'buf_pos', 'interp_pos', 'brr_addr', 'brr_offset', 'kon_delay', 'env_mode',
                 'env', 'hidden_env', 'output')

    def __init__(self):
        self.buf = [0] * 24
        self.buf_pos = 0
        self.interp_pos = 0
        self.brr_addr = 0
        self.brr_offset = 1
        self.kon_delay = 0
        self.env_mode = RELEASE
        self.env = 0
        self.hidden_env = 0
        self.output = 0


class DSP:
    def __init__(self):
        self.ram = None
        self.regs = bytearray(128)
        self.regs[0x6C] = 0xE0          # reset: soft reset, mute, echo writes off
        self.voices = [Voice() for _ in range(8)]
        self.counter = 0
        self.every_other = True
        self.new_kon = 0
        self.kon = 0
        self.noise = 0x4000
        self.echo_hist = [[0, 0] for _ in range(8)]
        self.echo_hist_pos = 0
        self.echo_offset = 0
        self.echo_length = 0
        self.samples = []               # interleaved stereo int16 output

    def read(self, addr):
        return self.regs[addr]

    def write(self, addr, value):
        self.regs[addr] = value
        if addr == 0x4C:
            self.new_kon = value
        elif addr == 0x7C:
            self.regs[0x7C] = 0         # any write clears ENDX

    def _rate_due(self, rate):
        return (self.counter + OFFSETS[rate]) % RATES[rate] == 0

    def _decode_brr(self, v):
        ram = self.ram
        header = ram[v.brr_addr]
        shift = header >> 4
        filt = header & 0x0C
        at = (v.brr_addr + v.brr_offset) & 0xFFFF
        nybbles = ram[at] << 8 | ram[(at + 1) & 0xFFFF]
        buf = v.buf
        pos = v.buf_pos
        for _ in range(4):
            s = (nybbles >> 12) & 15
            if s & 8:
                s -= 16
            nybbles = (nybbles << 4) & 0xFFFF
            s = (s << shift) >> 1
            if shift >= 13:
                s = -2048 if s < 0 else 0
            p1 = buf[pos + 11]
            p2 = buf[pos + 10] >> 1
            if filt >= 8:
                s += p1
                s -= p2
                if filt == 8:
                    s += p2 >> 4
                    s += (p1 * -3) >> 6
                else:
                    s += (p1 * -13) >> 7
                    s += (p2 * 3) >> 4
            elif filt:
                s += p1 >> 1
                s += (-p1) >> 5
            s = s16(clamp16(s) * 2)
            buf[pos] = buf[pos + 12] = s
            pos += 1
        v.buf_pos = pos % 12

    def _envelope(self, v, index):
        env = v.env
        regs = self.regs
        base = index << 4
        if v.env_mode == RELEASE:
            env -= 8
            v.env = env if env > 0 else 0
            return
        adsr0 = regs[base + 5]
        if adsr0 & 0x80:
            data = regs[base + 6]
            if v.env_mode >= DECAY:
                env -= 1
                env -= env >> 8
                rate = data & 0x1F
                if v.env_mode == DECAY:
                    rate = ((adsr0 >> 3) & 0x0E) + 0x10
            else:
                rate = (adsr0 & 0x0F) * 2 + 1
                env += 0x20 if rate < 31 else 0x400
        else:
            data = regs[base + 7]
            mode = data >> 5
            if mode < 4:
                env = data * 0x10
                rate = 31
            else:
                rate = data & 0x1F
                if mode == 4:
                    env -= 0x20
                elif mode < 6:
                    env -= 1
                    env -= env >> 8
                else:
                    env += 0x20
                    if mode > 6 and (v.hidden_env & 0xFFFFFFFF) >= 0x600:
                        env += 0x8 - 0x20
        if (env >> 8) == (data >> 5) and v.env_mode == DECAY:
            v.env_mode = SUSTAIN
        v.hidden_env = env
        if env < 0 or env > 0x7FF:
            env = 0 if env < 0 else 0x7FF
            if v.env_mode == ATTACK:
                v.env_mode = DECAY
        if self._rate_due(rate):
            v.env = env

    def sample(self):
        regs = self.regs
        ram = self.ram
        self.counter = self.counter - 1 if self.counter else COUNTER_RANGE - 1
        flg = regs[0x6C]
        if self._rate_due(flg & 0x1F):
            feedback = (self.noise << 13) ^ (self.noise << 14)
            self.noise = (feedback & 0x4000) ^ (self.noise >> 1)
        self.every_other = not self.every_other
        if self.every_other:
            self.kon = self.new_kon
            self.new_kon &= ~self.kon
            koff = regs[0x5C]
        else:
            koff = 0
        kon = self.kon if self.every_other else 0

        # Echo input: newest buffer sample enters the FIR history.
        if self.echo_offset == 0:
            self.echo_length = (regs[0x7D] & 0x0F) * 0x800
        echo_ptr = ((regs[0x6D] << 8) + self.echo_offset) & 0xFFFF
        self.echo_hist_pos = (self.echo_hist_pos + 1) & 7
        hist = self.echo_hist
        newest = hist[self.echo_hist_pos]
        for ch in (0, 1):
            a = (echo_ptr + ch * 2) & 0xFFFF
            newest[ch] = s16(ram[a] | ram[(a + 1) & 0xFFFF] << 8) >> 1
        fir = [s8(regs[(i << 4) | 0x0F]) for i in range(8)]
        echo_in = [0, 0]
        for ch in (0, 1):
            total = 0
            for i in range(7):
                total += (hist[(self.echo_hist_pos + 1 + i) & 7][ch] * fir[i]) >> 6
            total = s16(total)
            total += s16((hist[self.echo_hist_pos][ch] * fir[7]) >> 6)
            echo_in[ch] = clamp16(total) & ~1

        main = [0, 0]
        echo_out = [0, 0]
        pmon, non, eon = regs[0x2D], regs[0x3D], regs[0x4D]
        dir_base = regs[0x5D] << 8
        endx = regs[0x7C]
        previous = 0
        for index, v in enumerate(self.voices):
            bit = 1 << index
            base = index << 4
            pitch = regs[base + 2] | (regs[base + 3] & 0x3F) << 8
            if pmon & bit and index:
                pitch += ((previous >> 5) * pitch) >> 10
            if v.kon_delay:
                if v.kon_delay == 5:
                    entry = (dir_base + regs[base + 4] * 4) & 0xFFFF
                    v.brr_addr = ram[entry] | ram[(entry + 1) & 0xFFFF] << 8
                    v.brr_offset = 1
                    v.buf_pos = 0
                v.env = 0
                v.hidden_env = 0
                v.kon_delay -= 1
                v.interp_pos = 0x4000 if v.kon_delay & 3 else 0
                pitch = 0
            # Interpolated sample, or noise.
            if non & bit:
                out = s16(self.noise * 2)
            else:
                offset = (v.interp_pos >> 4) & 0xFF
                start = (v.interp_pos >> 12) + v.buf_pos
                b = v.buf
                out = (GAUSS[255 - offset] * b[start]) >> 11
                out += (GAUSS[511 - offset] * b[start + 1]) >> 11
                out += (GAUSS[256 + offset] * b[start + 2]) >> 11
                out = s16(out)
                out += (GAUSS[offset] * b[start + 3]) >> 11
                out = clamp16(out) & ~1
            out = ((out * v.env) >> 11) & ~1
            v.output = out
            previous = out
            regs[base + 8] = (v.env >> 4) & 0xFF
            regs[base + 9] = (out >> 8) & 0xFF
            header = ram[v.brr_addr]
            # A block that ends without looping silences the voice immediately.
            if flg & 0x80 or header & 3 == 1:
                v.env_mode = RELEASE
                v.env = 0
            if koff & bit:
                v.env_mode = RELEASE
            if kon & bit:
                v.kon_delay = 5
                v.env_mode = ATTACK
                endx &= ~bit
            if not v.kon_delay:
                self._envelope(v, index)
            # Advance the BRR stream and the pitch counter.
            if v.interp_pos >= 0x4000:
                self._decode_brr(v)
                v.brr_offset += 2
                if v.brr_offset >= 9:
                    v.brr_addr = (v.brr_addr + 9) & 0xFFFF
                    if header & 1:
                        entry = (dir_base + regs[base + 4] * 4 + 2) & 0xFFFF
                        v.brr_addr = ram[entry] | ram[(entry + 1) & 0xFFFF] << 8
                        endx |= bit
                    v.brr_offset = 1
            v.interp_pos = min((v.interp_pos & 0x3FFF) + pitch, 0x7FFF)
            if out:
                for ch in (0, 1):
                    amp = (out * s8(regs[base + ch])) >> 7
                    main[ch] = clamp16(main[ch] + amp)
                    if eon & bit:
                        echo_out[ch] = clamp16(echo_out[ch] + amp)
        regs[0x7C] = endx

        efb = s8(regs[0x0D])
        left_right = []
        for ch in (0, 1):
            value = s16((main[ch] * s8(regs[0x0C | ch << 4])) >> 7)
            value += s16((echo_in[ch] * s8(regs[0x2C | ch << 4])) >> 7)
            left_right.append(0 if flg & 0x40 else clamp16(value))
            echo_out[ch] = clamp16(echo_out[ch] + s16((echo_in[ch] * efb) >> 7)) & ~1
        if not flg & 0x20:
            for ch in (0, 1):
                a = (echo_ptr + ch * 2) & 0xFFFF
                value = echo_out[ch] & 0xFFFF
                ram[a] = value & 0xFF
                ram[(a + 1) & 0xFFFF] = value >> 8
        self.echo_offset += 4
        if self.echo_offset >= self.echo_length:
            self.echo_offset = 0
        self.samples.extend(left_right)

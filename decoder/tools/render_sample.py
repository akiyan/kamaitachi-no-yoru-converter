#!/usr/bin/env python3
"""Render one BRR instrument from the ROM sample table as a single S-DSP voice.

Sample records at $10:8000 are [loop offset:2][ADSR1][ADSR2][GAIN][tuning:2]
followed by BRR blocks. The voice is keyed on with the pitch and envelope the
original driver uses, and the dry left output is returned until the sample ends.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import wave

from sdsp import DSP
from spc_host import SAMPLE_TABLE, table_record

DIRECTORY = 0x0200
BRR_START = 0x1000
DSP_RATE = 32040


def sample_record(rom, sample_id):
    start, length = table_record(rom, SAMPLE_TABLE, sample_id)
    header = rom[start:start + 7]
    return dict(loop_offset=int.from_bytes(header[0:2], 'little'), adsr1=header[2], adsr2=header[3],
                gain=header[4], brr=bytes(rom[start + 7:start + length]))


def render_sample(rom, sample_id, pitch, adsr1=None, adsr2=None, gain=None, seconds=2.0, echo=None):
    """The left output of one voice playing the sample, until it goes silent or `seconds` run out.

    echo: {evol, efb, edl, fir} as the driver sets them for a song (rom_song.echo_of). The S-DSP's echo
    then runs as well, so the rendered sound carries the tail the source has, and the render goes on past
    the voice's own silence to let that tail ring. A port whose chip has no echo can bake this into the
    PCM it renders from the ROM.
    """
    record = sample_record(rom, sample_id)
    brr = record['brr']
    if len(brr) % 9 or BRR_START + len(brr) > 0x10000:
        raise ValueError(f'Unexpected BRR length for sample {sample_id}')
    ram = bytearray(0x10000)
    ram[BRR_START:BRR_START + len(brr)] = brr
    loop = BRR_START + min(record['loop_offset'], len(brr) - 9)
    ram[DIRECTORY:DIRECTORY + 4] = bytes([BRR_START & 0xFF, BRR_START >> 8, loop & 0xFF, loop >> 8])
    dsp = DSP()
    dsp.ram = ram
    settings = {0x5D: DIRECTORY >> 8, 0x6C: 0x20, 0x0C: 0x7F, 0x1C: 0x7F, 0x2C: 0, 0x3C: 0, 0x4D: 0,
                0x00: 0x7F, 0x01: 0x7F, 0x02: pitch & 0xFF, 0x03: pitch >> 8 & 0x3F, 0x04: 0,
                0x05: record['adsr1'] if adsr1 is None else adsr1,
                0x06: record['adsr2'] if adsr2 is None else adsr2,
                0x07: record['gain'] if gain is None else gain}
    if echo:
        # The echo buffer sits above the sample, aligned to a page as the chip wants (ESA counts pages).
        start = (BRR_START + len(brr) + 0xFF) >> 8
        if (start << 8) + (echo['edl'] & 0x0F) * 0x800 > 0x10000:
            raise ValueError(f'No room for the echo buffer after sample {sample_id}')
        settings.update({0x6C: 0x00, 0x6D: start, 0x7D: echo['edl'] & 0x0F, 0x0D: echo['efb'] & 0xFF,
                         0x2C: echo['evol'] & 0xFF, 0x3C: echo['evol'] & 0xFF, 0x4D: 1})
        for index, value in enumerate(echo['fir']):
            settings[0x0F | index << 4] = value & 0xFF
    for address, value in settings.items():
        dsp.write(address, value)
    dsp.write(0x4C, 1)
    voice = dsp.voices[0]
    started = False
    for _ in range(round(seconds * DSP_RATE)):
        dsp.sample()
        started = started or voice.env > 0
        if started and voice.env == 0 and not echo:
            break
    left = dsp.samples[0::2]
    while left and left[-1] == 0:
        left.pop()
    return left


def write_wave(path, samples, rate=DSP_RATE):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
        stream.writeframes(b''.join(int(v).to_bytes(2, 'little', signed=True) for v in samples))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('rom', type=Path)
    parser.add_argument('sample', type=int)
    parser.add_argument('pitch', type=lambda v: int(v, 0))
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    data = args.rom.read_bytes()
    if len(data) % 0x8000 == 512:
        data = data[512:]
    write_wave(args.output, render_sample(data, args.sample, args.pitch))

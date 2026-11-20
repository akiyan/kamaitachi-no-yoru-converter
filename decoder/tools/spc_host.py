"""Talk to the original SPC700 driver the way the game's 65816 code does.

The protocol follows the CPU routines at $00:E177-$00:E8C9:
  * command packet: wait for the SPC's bit 7 acknowledgement, write ports 1-3,
    toggle bit 0 of port 0 with bit 7 clear; the reply arrives on port 0.
  * data packet: the same handshake with bit 7 of port 0 set, three bytes each.
  * the SPC answers bit 6 when it needs a sequence (command $10) or a sample
    (command $00); the CPU then sends the 16-bit length and the record bytes.
Sequences come from the table at $23:82EC, samples from $10:8000, and the
samples each sequence needs from $00:DE18. All of them are read from the ROM.
"""
from __future__ import annotations

from romlib import lorom_to_file
from sdsp import DSP
from spc_core import SPC700
from spc_upload_sim import rebuild_aram

SEQUENCE_TABLE = 0x2382EC
SAMPLE_TABLE = 0x108000
SAMPLE_LISTS = 0x00DE18
CMD_PLAY = 0x0C
CMD_SEQUENCE = 0x10
CMD_SAMPLE = 0x00
CMD_CONTROL = 0x05
SAMPLE_RATE = 32000
SPC_CLOCK = 1024000


def table_record(rom, table, index):
    """Return (file offset of data, length) of record ``index`` in a length-prefixed table."""
    offset = lorom_to_file(table)
    for _ in range(index):
        offset += (rom[offset] | rom[offset + 1] << 8) + 2
    return offset + 2, rom[offset] | rom[offset + 1] << 8


def sample_lists(rom, sequence):
    """Samples sent before the first play and those sent once a sound has started.

    Each $00:DE18 entry is [total][before][sample IDs...] ($00:E873 / $00:E89A).
    """
    offset = lorom_to_file(SAMPLE_LISTS)
    for _ in range(sequence):
        offset += rom[offset] + 2
    total, before = rom[offset], rom[offset + 1]
    ids = list(rom[offset + 2:offset + 2 + total])
    return ids[:before], ids[before:]


def sample_list(rom, sequence):
    return sample_lists(rom, sequence)[0]


class Host:
    def __init__(self, rom, timeout_cycles=SPC_CLOCK * 4):
        self.rom = rom
        aram, entry, _blocks, _end = rebuild_aram(rom)
        self.dsp = DSP()
        self.spc = SPC700(bytearray(aram), self.dsp, entry)
        self.timeout = timeout_cycles
        self.toggle = 0
        self.strobe = 0
        self.log = []

    def run_until(self, condition, step=64):
        limit = self.spc.cycles + self.timeout
        while not condition():
            if self.spc.cycles > limit:
                raise TimeoutError(f'SPC did not respond: ports {self.spc.out_ports}')
            self.spc.run(step)

    def boot(self):
        """Driver handshake at ARAM $13D8: the CPU writes "Chun", the SPC answers "SOFT"."""
        self.spc.in_ports[:] = [0x43, 0x68, 0x75, 0x6E]
        self.run_until(lambda: self.spc.out_ports == [0x53, 0x4F, 0x46, 0x54])
        self.spc.in_ports[0] = 0
        self.run_until(lambda: self.spc.out_ports[0] == 0)

    def _acknowledged(self):
        return not (self.spc.out_ports[0] ^ self.toggle) & 0x80

    def _packet(self, values, data):
        self.run_until(self._acknowledged)
        self.toggle ^= 0x80
        for port, value in enumerate(values, start=1):
            self.spc.in_ports[port] = value & 0xFF
        self.strobe ^= 1
        self.spc.in_ports[0] = (0x80 if data else 0) | self.strobe

    def command(self, *values):
        self._packet(values, False)
        self.run_until(self._acknowledged)
        reply = self.spc.out_ports[0]
        self.log.append((self.spc.cycles, values, reply))
        return reply

    def upload(self, command, index, table):
        if not self.command(command, index) & 0x40:
            return False
        start, length = table_record(self.rom, table, index)
        if not self.command(length & 0xFF, length >> 8) & 0x40:
            return False
        remaining = length
        offset = start
        while remaining >= 0:
            self._packet(self.rom[offset:offset + 3], True)
            offset += 3
            remaining -= 3
        return True

    def play(self, sequence, control=0, deferred_delay=0):
        """Start a sound as $00:E1CD does, uploading data the SPC reports missing.

        ``deferred_delay`` SPC cycles pass before the samples the driver needs only
        after the start are sent ($00:E5FF on a later queue pass).
        """
        before, after = sample_lists(self.rom, sequence)
        reply = self.command(CMD_PLAY, sequence, control)
        if not reply & 0x40:
            self.upload(CMD_SEQUENCE, sequence, SEQUENCE_TABLE)
            for sample in before:
                self.upload(CMD_SAMPLE, sample, SAMPLE_TABLE)
            reply = self.command(CMD_PLAY, sequence, control)
        # Bit 6 confirms the start; music records ($00-$46) also report bit 5.
        if not reply & 0x40:
            raise RuntimeError(f'SPC did not start sound {sequence}: reply {reply:02X}')
        self.started = self.spc.cycles
        if not reply & 0x20 and after:
            self.spc.run(deferred_delay)
            for sample in after:
                self.upload(CMD_SAMPLE, sample, SAMPLE_TABLE)
        return reply

    def control(self, sequence, program):
        """Apply a sound control program (APU command $05, CPU queue command $08)."""
        return self.command(CMD_CONTROL, sequence, program)

    def render(self, samples):
        """Run the SPC for ``samples`` DSP samples and return interleaved stereo int16."""
        start = len(self.dsp.samples)
        self.spc.run(samples * 32)
        return self.dsp.samples[start:start + samples * 2]

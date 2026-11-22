"""A song that starts inside a MIDI file, as a selector of the source's sound driver starts inside a song."""
import struct

META, SYSEX, SYSEX_MORE = 0xFF, 0xF0, 0xF7
END_OF_TRACK = 0x2F
NOTE_OFF, NOTE_ON = 0x8, 0x9
TWO_BYTES = (0x8, 0x9, 0xA, 0xB, 0xE)


def _number(data, at):
    value = 0
    while True:
        byte = data[at]
        at += 1
        value = value << 7 | byte & 0x7F
        if byte < 0x80:
            return value, at


def _encode(value):
    out = [value & 0x7F]
    while value > 0x7F:
        value >>= 7
        out.append(value & 0x7F | 0x80)
    return bytes(reversed(out))


def _events(track):
    """(tick, event bytes with their status) of one track."""
    at, tick, status = 0, 0, None
    while at < len(track):
        delta, at = _number(track, at)
        tick += delta
        if track[at] & 0x80:
            status = track[at]
            at += 1
        elif status is None or status >= SYSEX:
            raise ValueError('MIDI data without a status')
        if status in (META, SYSEX, SYSEX_MORE):
            first = at
            if status == META:
                at += 1
            size, at = _number(track, at)
            at += size
            yield tick, bytes([status]) + track[first:at]
        elif status > SYSEX:
            raise ValueError('Unexpected MIDI status')
        else:
            size = 2 if status >> 4 in TWO_BYTES else 1
            yield tick, bytes([status]) + track[at:at + size]
            at += size


def start_at(midi, start):
    """The file from tick `start` on. What was set before (tempo, programs, controllers, bends)
    comes first, in its order; notes that began before are left out, with their releases."""
    if midi[:4] != b'MThd' or start < 0:
        raise ValueError('Expected a MIDI file and a tick inside it')
    size, kind, count, division = struct.unpack('>IHHH', midi[4:14])
    if division & 0x8000:
        raise ValueError('SMPTE time is not supported')
    tracks, at = [], 8 + size
    sounding = False
    for _ in range(count):
        if midi[at:at + 4] != b'MTrk':
            raise ValueError('Expected a MIDI track')
        length = int.from_bytes(midi[at + 4:at + 8], 'big')
        track = midi[at + 8:at + 8 + length]
        at += 8 + length
        kept, held, last = [], {}, 0
        for tick, event in _events(track):
            if event[:2] == bytes([META, END_OF_TRACK]):
                last = max(0, tick - start)
                continue
            command = event[0] >> 4
            if command in (NOTE_ON, NOTE_OFF):
                note = (event[0] & 15, event[1])
                if command == NOTE_ON and event[2]:
                    held.setdefault(note, []).append(tick >= start)
                    if tick < start:
                        continue
                    sounding = True
                elif not held.get(note) or not held[note].pop(0):
                    continue            # the release of a note that is left out
            kept.append((max(0, tick - start), event))
        body, previous = bytearray(), 0
        for tick, event in kept:
            body += _encode(tick - previous) + event
            previous = tick
        body += _encode(max(last, previous) - previous) + bytes([META, END_OF_TRACK, 0])
        tracks.append(b'MTrk' + len(body).to_bytes(4, 'big') + body)
    if not sounding:
        raise ValueError('No note starts after that tick')
    return midi[:8 + size] + b''.join(tracks)

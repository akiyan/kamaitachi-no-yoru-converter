#!/usr/bin/env python3
"""The staff roll's pictures on the Game Gear, kept off its pages' appearances (docs/gg.md).

The source scrolls the roll over the ending's pictures: a section's text comes in at the
bottom while its picture fades in, and pictures change under lines anywhere on the screen.
The Game Gear shows the roll a page at a time (gg_credits), at the frame its first line
reaches the source's center; a picture changed at the source's frame could then be fading
or black as a page appears (the user, 2026-11-25: the picture before the text; the
pictures not far from the source's).

timeline() follows the roll's commands from CREDITS as text.c runs them: SYNC waits, fades
(start_fade's steps, no earlier than the source's measured frame from the last input,
gg_text.input_delays), picture loads and figure frames, in frames from the roll's start.
Its blocks are the picture changes: from a FADE_OUT (or the first picture) to the end of the
next picture's fade-in.

schedule() keeps every change where the source has it (ending at the same frame) unless it
would take in a page's appearance, from LEAD frames before to HOLD frames after it; such a
change moves the least it can, earlier or later, to clear it. The waits between the changes
are stretched or shrunk with them.

waits() gives, for the roll's SYNC tokens, the frame from the roll's start at which each
ends; gg_text emits ROLL_AT for them (absolute, so a slow frame does not add up) and leaves
out the roll's INPUT_DELAYs, which would hold a change moved earlier back to the source's frame.
"""
LEAD = 30                       # frames a picture is done before a page appears
HOLD = 30                       # frames after a page appears before its picture changes
GAP = 30                        # frames between two changes at the least
FADE_OUT_DELAY = 4              # SCENE_FADE_OUT_DELAY (background-transition-timing.json fade_out_frames)
FLASH_FRAMES = 16               # text.c flash()
EFFECT_FLASH = 17
# Frames from the last input to the roll's start on the source: engine service $01 at 128,009 and the
# 2026-11-22 comparison input's last key at 127,510 (staff-roll-timing.json, docs/staff-roll.md).
ROLL_FROM_INPUT = 499
SCENE_TOKENS = ('bg', 'bg_out', 'figure', 'effect')


def fade_frames(fade_in, speed, maximum):
    """text.c start_fade's steps."""
    delta = 32768 // (1 + 6 * (127 - speed))
    top = maximum << 10
    count = top // delta + 1 if fade_in else (top + delta - 1) // delta
    return max(count, 1)


def timeline(tokens, start, scene, delays=None, measured=True):
    """From the CREDITS token at `start`: (syncs, blocks), frames from the roll's start. syncs: [(token
    index, end)]; blocks: [dict(issued, done, length)]: issued when its first command runs, done when the
    picture's fade-in ends, length the frames it takes from its issue without the measured delays.
    scene: the way's scene commands (one per scene token from the way's first token); delays:
    {token index: frames from the last input} (gg_text.input_delays), used when `measured`."""
    delays = delays or {}
    k = sum(1 for token in tokens[:start] if token[0] in SCENE_TOKENS)
    t, fade_end, black = 0, 0, True
    syncs, blocks, block = [], [], None

    def ready(index, natural):
        if measured and index in delays:
            return max(natural, delays[index] - 1 - ROLL_FROM_INPUT)
        return natural

    for index in range(start + 1, len(tokens)):
        token = tokens[index]
        kind = token[0]
        command = None
        if kind in SCENE_TOKENS:
            command = scene[k]
            k += 1
        if kind == 'sync':
            t += token[1] * 10
            syncs.append((index, t))
        elif kind == 'bg_out':
            t = max(t, fade_end)
            block = block or dict(issued=t, length=0)
            if not black:
                count = fade_frames(False, token[1], command['maximum'])
                fade_end = ready(index, t + FADE_OUT_DELAY) + count
                block['length'] += FADE_OUT_DELAY + count
                black = True
            if token[2]:
                t = max(t, fade_end)
        elif kind == 'bg':
            t = max(t, fade_end)
            block = block or dict(issued=t, length=0)
            count = fade_frames(True, token[2], command['maximum'])
            fade_end = ready(index, t + command['load']) + count
            black = False
            blocks.append(dict(block, done=fade_end, length=block['length'] + command['load'] + count))
            block = None
            if token[3]:
                t = fade_end
            t += sum(stay for _, stay in command['steps'])
        elif kind == 'figure':
            t += sum(stay for _, stay in command['steps'])
        elif kind == 'effect' and token[1] == EFFECT_FLASH:
            t = max(t, fade_end) + FLASH_FRAMES
    return syncs, blocks


def schedule(blocks, pages):
    """New issue frames of the blocks (each `length` long, ending at `done` on the source). pages: the
    frames from the roll's start at which the pages appear."""
    windows = [(page - LEAD, page + HOLD) for page in pages]
    out, floor = [], 0
    for block in blocks:
        length, wanted = block['length'], block['done'] - block['length']

        def clear(at):
            return at >= floor and all(at + length <= low or at >= high for low, high in windows)

        tried = [wanted, floor] + [at for low, high in windows for at in (low - length, high)]
        fits = [at for at in tried if clear(at)]
        new = min(fits, key=lambda at: (abs(at - wanted), at > wanted)) if fits else max(wanted, floor)
        out.append(new)
        floor = new + length + GAP
    return out


def waits(tokens, start, scene, pages, delays=None):
    """{SYNC token index: end frame from the roll's start} with the changes placed by schedule()."""
    _, blocks = timeline(tokens, start, scene, delays)
    natural_syncs, natural = timeline(tokens, start, scene, measured=False)
    issues = schedule(blocks, pages)
    # Each change's span in the natural timeline (no measured delays: the SYNCs are relative there) and its new one.
    spans = [(b['issued'], b['issued'] + b['length'], new, new + b['length']) for b, new in zip(natural, issues)]
    out = {}
    for index, end in natural_syncs:
        after = next((s for s in spans if s[0] >= end), None)
        before = next((s for s in reversed(spans) if s[1] <= end), None)
        if after is not None and after[0] == end:
            out[index] = after[2]
        elif after is None:
            out[index] = end - before[1] + before[3] if before else end
        elif before is None:
            out[index] = round(after[2] * end / after[0]) if after[0] else after[2]
        else:
            span, new_span = after[0] - before[1], after[2] - before[3]
            out[index] = before[3] + (round((end - before[1]) * new_span / span) if span > 0 else new_span)
    return out

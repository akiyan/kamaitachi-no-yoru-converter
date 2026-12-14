"""The fixed ROM's random-access story instructions (main.c portInstruction)."""


def encode(program):
    """Keep an instruction's low bits and name the rest in a table, all in one word.

    The input is already in ROM units (port_route.by_instruction): two words per instruction,
    with jumps naming instructions. Text page numbers, for example, share the same upper bits
    over long stretches. Keep as many low bits as fit so the table is as small as possible.
    A very short or diverse program can be smaller left as pairs of words instead.
    """
    if not program or len(program) % 2 or any(not 0 <= word <= 0xFFFF for word in program):
        raise ValueError('Expected pairs of 16-bit story words')
    instructions = [op << 16 | arg for op, arg in zip(program[::2], program[1::2])]
    for bits in range(15, -1, -1):
        mask = (1 << bits) - 1
        prefixes = list(dict.fromkeys(value & ~mask for value in instructions))
        if len(prefixes) > 1 << (16 - bits):
            continue
        if 4 * len(prefixes) >= 2 * len(instructions):
            break
        codes = {prefix: i << bits for i, prefix in enumerate(prefixes)}
        return bits, prefixes, [codes[value & ~mask] | (value & mask) for value in instructions]
    return None, [], instructions


def header(program):
    bits, prefixes, codes = encode(program)
    # The interpreter still counts logical words, including beyond word 65535.
    lines = [f'#define NVL_PROG_LEN {len(program)}UL']
    if prefixes:
        lines += [f'#define NVL_PROG_BITS {bits}',
                  'static const unsigned long NVL_PROG_PREFIX[] = {'
                  + ','.join(f'0x{v:08X}UL' for v in prefixes) + '};',
                  'static const unsigned short NVL_PROG[] = {' + ','.join(map(str, codes)) + '};']
    else:
        lines.append('static const unsigned long NVL_PROG[] = {' + ','.join(f'0x{v:08X}UL' for v in codes) + '};')
    return lines

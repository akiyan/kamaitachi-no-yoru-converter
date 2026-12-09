"""Build the source port's procedural snowfall graphics: the fine grains of the snow patterns.

The bigger flakes are the source's sprites, which the runtime moves by the source's motion lists and
draws into each frame (main.c PORT_FLAKES, converter/md/snow_flakes.py)."""

from argparse import ArgumentParser
from itertools import accumulate
from math import sin, tau
from pathlib import Path
from random import Random
from struct import pack


WIDTH, HEIGHT, SPRITE_SIZE, TILE_SIZE = 96, 64, 32, 8
LIGHT_FRAMES, HEAVY_FRAMES = 64, 96
HEAVY_FAR_PIXELS, HEAVY_NEAR_PIXELS = 132, 0
HEAVY_RUNS = 12  # Three shades, two layers, two X parities.
HEAVY_FRAME_BYTES = HEAVY_RUNS + 2 * (HEAVY_FAR_PIXELS + HEAVY_NEAR_PIXELS)

def scatter(rng, count, choices):
    """Scatter without a cell grid, choosing between random candidates."""
    points = [(rng.uniform(0, WIDTH), rng.uniform(0, HEIGHT))]

    def distance_from_nearest(candidate):
        x, y = candidate
        distances = []
        for px, py in points:
            dx, dy = abs(x - px), abs(y - py)
            distances.append(min(dx, WIDTH - dx) ** 2 + min(dy, HEIGHT - dy) ** 2)
        return min(distances)

    for _ in range(count - 1):
        candidates = [(rng.uniform(0, WIDTH), rng.uniform(0, HEIGHT)) for _ in range(choices)]
        points.append(max(candidates, key=distance_from_nearest))
    return points


def drift(rng, frames, amount):
    """Give a flake its own wander with zero net displacement per loop."""
    steps = [rng.uniform(-amount, amount) for _ in range(frames)]
    mean = sum(steps) / frames
    return tuple(accumulate((step - mean for step in steps[:-1]), initial=0))


def frame_order():
    """The pixels (y * WIDTH + x) in the order of a frame's nibbles: sprites in scan order, their
    tiles in VDP column order, two pixels a byte (the left one high)."""
    order = []
    for sprite_y in range(0, HEIGHT, SPRITE_SIZE):
        for sprite_x in range(0, WIDTH, SPRITE_SIZE):
            for tile_x in range(sprite_x, sprite_x + SPRITE_SIZE, TILE_SIZE):
                for tile_y in range(sprite_y, sprite_y + SPRITE_SIZE, TILE_SIZE):
                    for y in range(tile_y, tile_y + TILE_SIZE):
                        order.extend(range(y * WIDTH + tile_x, y * WIDTH + tile_x + TILE_SIZE))
    return order


def pack_frame(pixels):
    order = frame_order()
    return bytes((pixels[order[k]] << 4) | pixels[order[k + 1]] for k in range(0, len(order), 2))


def make_particles(heavy):
    rng = Random(67081 if heavy else 7409)
    frames = HEAVY_FRAMES if heavy else LIGHT_FRAMES
    finer = scatter(rng, HEAVY_FAR_PIXELS if heavy else 84, 2)
    shades = (1, 1, 1, 2, 2, 3)
    particles = []
    for x, y in finer:
        pixels = ((0, 0, rng.choice(shades)),)
        particles.append((x, y, pixels, 0, drift(rng, frames, 0.45), drift(rng, frames, 0.45)))
    return particles


def make_light_frames():
    """The light snow's frames as pixel values (y * WIDTH + x), 0 to 3."""
    particles = make_particles(False)
    frames = []
    for frame in range(LIGHT_FRAMES):
        time = frame / LIGHT_FRAMES
        angle = tau * time
        # Complete a whole number of wraps in each direction.
        dx = -WIDTH * time
        dy = HEIGHT * 2 * time
        pixels = bytearray(WIDTH * HEIGHT)
        for x0, y0, shape, fast, wander_x, wander_y in particles:
            y = y0 + dy + fast * HEIGHT * time + wander_y[frame]
            # A small wave bends the particle trajectories across the field.
            shear = 1.3 * sin(tau * y / HEIGHT - angle)
            x = round(x0 + dx + shear + wander_x[frame])
            y = round(y)
            for px, py, value in shape:
                i = ((y + py) % HEIGHT) * WIDTH + ((x + px) % WIDTH)
                if value > pixels[i]:
                    pixels[i] = value
        frames.append(pixels)
    return frames


def make_light_animation():
    """The light snow's frames as the sprite tiles the runtime sends (3,072 bytes a frame)."""
    return b''.join(pack_frame(pixels) for pixels in make_light_frames())


def make_light_points():
    """The light snow as its grains: about 84 a frame, where the tiles took 3,072 bytes (196,608 in
    all, now about 11 KB; 2026-12-09). LIGHT_FRAMES + 1 u16 offsets in words (frame f's bytes from
    offset[f] to offset[f + 1]), then a u16 for each byte of the frame that is not 0: the byte's
    place << 4, then the shades of its left and right pixel (0 to 3) in two bits each. The runtime
    clears the frame and writes the bytes (main.c portSnowLoadFrame, snowGrainBytes), which makes
    make_light_animation's frames."""
    offsets, body = [], bytearray()
    for pixels in make_light_frames():
        offsets.append(LIGHT_FRAMES + 1 + len(body) // 2)
        for at, byte in enumerate(pack_frame(pixels)):
            if byte:
                if byte & 0xCC:
                    raise ValueError('A light snow grain is brighter than 3')
                body += pack('>H', at << 4 | (byte >> 4) << 2 | byte & 3)
    offsets.append(LIGHT_FRAMES + 1 + len(body) // 2)
    return b''.join(pack('>H', o) for o in offsets) + bytes(body)


def make_heavy_points():
    # The runtime moves the fine and accent layers independently. These frames
    # retain their initial spread and add only periodic local wander.
    particles = make_particles(True)
    animation = bytearray()
    # Duplicate the offset tables so a scrolling base plus the point index wraps.
    for x in range(2 * WIDTH):
        px = x % WIDTH
        animation.extend(pack('>H', (px // TILE_SIZE) * 128 + (px % TILE_SIZE) // 2))
    for y in range(2 * HEIGHT):
        py = y % HEIGHT
        animation.extend(pack('>H', (py % SPRITE_SIZE) * 4 + (1536 if py >= SPRITE_SIZE else 0)))

    for frame in range(HEAVY_FRAMES):
        depth = 1.75 * sin(tau * frame / HEAVY_FRAMES)
        runs = [bytearray() for _ in range(HEAVY_RUNS)]
        for i, (x0, y0, shape, fast, wander_x, wander_y) in enumerate(particles):
            x = round(x0 + 2.5 * sin(tau * y0 / HEIGHT) + wander_x[frame])
            y = round(y0 + fast * depth + wander_y[frame])
            for px, py, shade in shape:
                dot_x, dot_y = (x + px) % WIDTH, (y + py) % HEIGHT
                layer = i >= HEAVY_FAR_PIXELS
                run = (shade - 1) * 4 + layer * 2 + (dot_x & 1)
                # Indices count bytes so the 68000 can address the word tables directly.
                runs[run].extend((2 * dot_y, 2 * dot_x))
        if sum(len(run) for run in runs) + HEAVY_RUNS != HEAVY_FRAME_BYTES:
            raise ValueError("Blizzard point frame does not match its fixed descriptor count")
        for run in runs:
            animation.append(len(run) // 2)
            animation.extend(run)
    return animation


def build(output: Path):
    output.mkdir(parents=True, exist_ok=True)
    (output / "port_snow_light.bin").write_bytes(make_light_points())
    (output / "port_snow_heavy.bin").write_bytes(make_heavy_points())


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    build(parser.parse_args().output)

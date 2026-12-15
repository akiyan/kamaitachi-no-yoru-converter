"""Use the worker's SPC700/S-DSP for both PCM and PSG sound effects."""
import json

import numpy as np
import effects_js
import web_js
import gg_sfx
import render_route_sfx


class Host:
    """Only PCM needs conversion. Forward all commands and timing to the JS host."""

    def __init__(self, tools, rom):
        self.js = effects_js.boot()

    def __getattr__(self, name):
        return getattr(self.js, name)

    def render(self, count):
        return np.frombuffer(self.js.render(count).to_bytes(), dtype='<i2')


def trace(tools, rom, logicals, frames, switch=None):
    """gg_sfx.trace, shared with MSX: transfer one DSP snapshot per port frame."""
    host = Host(tools, rom)
    if switch is None:
        for logical in logicals:
            host.play(*render_route_sfx.sound_descriptor(rom, logical))
    else:
        control, delay, deferred = switch
        sequence, initial = render_route_sfx.sound_descriptor(rom, logicals[0])
        host.play(sequence, initial, deferred)
        host.spc.run(max(0, host.started + delay - host.spc.cycles))
        host.control(sequence, control)
    bounds = [round(f * gg_sfx.FRAME) for f in range(frames + 1)]
    audio = np.empty((bounds[-1], 2), dtype='<i2')
    out, samples = [], {}
    web_js.detail('効果音を解析中', 0, frames, 'フレーム')
    for start, stop in zip(bounds, bounds[1:]):
        stereo = host.render(stop - start)
        audio[start:stop] = stereo.reshape(-1, 2)
        frame = json.loads(effects_js.frame(host.js, stop - start))
        # JSON.stringify omits '.0' on a whole-valued JS number. Preserve
        # gg_sfx.trace's float fields even for silent voices / unity gains.
        frame['master'] = float(frame['master'])
        frame['echo'] = float(frame['echo'])
        frame['peak'] = int(np.max(np.abs(stereo.astype(np.int32)), initial=0))
        for voice in frame['voices']:
            if voice is None:
                continue
            voice['level'] = float(voice['level'])
            voice['volume'] = float(voice['volume'])
            key = voice['sample']
            if key and key not in samples:
                samples[key] = gg_sfx.sample_of(host.dsp.ram.to_bytes(), int(key[:2], 16), voice['srcn'])
        out.append(frame)
        web_js.detail('効果音を解析中', len(out), frames, 'フレーム')
    weighted = gg_sfx.loudness.k_weighted(audio.astype(np.float64) / 32768, gg_sfx.DSP_RATE)
    power = (weighted * weighted).sum(axis=1)
    for f, frame in enumerate(out):
        frame['power'] = float(power[bounds[f]:bounds[f + 1]].mean())
    return dict(frames=out, samples=samples)


def install():
    render_route_sfx._host = Host
    gg_sfx.trace = trace

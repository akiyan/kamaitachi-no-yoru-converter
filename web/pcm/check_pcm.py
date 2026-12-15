"""Synthetic CLI reference: from the checkout root run python web/pcm/check_pcm.py.

Run this same script under Pyodide to exercise the converter, not a duplicate
of its command lines. Neither side reads a ROM or any generated asset.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import wave

import numpy as np

sys.path[:0] = ['converter/' + name for name in ('common', 'gg', 'md')]
import build_route_sfx
import gg_sfx
import render_route_sfx
import rom_mml

if sys.platform == 'emscripten':
    from pcm import pcm_bridge
    pcm_bridge.install()
else:
    run = subprocess.run

    def limited(args, **kwargs):
        return run([args[0], '-filter_threads', '1', '-threads', '1', *args[1:]], **kwargs)

    subprocess.run = limited


def vectors(root):
    x = np.arange(32040 + 33, dtype=np.int64)
    pcm = np.column_stack([x*x*43 - 221*x + 74, x*45371 - 32767]).astype('<i2')
    stereo = render_route_sfx.resample(pcm)
    result = {'stereo': hashlib.sha256(stereo.tobytes()).hexdigest()}

    # Stub only the sound source. Keep GG's PCM rendering and PSG encoding.
    (root / 'original.smc').write_bytes(b'')
    render_route_sfx.sound_descriptor = lambda *args: (0, 0)
    render_route_sfx.render_sound = lambda *args: stereo
    result['gg'] = hashlib.sha256(gg_sfx.render_pcm(root, 0)).hexdigest()

    drums = hashlib.sha256()
    sys.modules['render_sample'] = SimpleNamespace(render_sample=lambda *args, **kw: pcm[:, 0].tolist())
    for rate, band in [(4000, None), (8000, None), (6650, None), (13300, None), (14000, None), (14000, 3500)]:
        instrument = (1, 0, 0, -0.1, 'drum.wav', 1.0, rate, band)
        rom_mml.render_drums(None, [instrument], root)
        with wave.open(str(root / 'drum.wav')) as wav:
            assert (wav.getframerate(), wav.getsampwidth(), wav.getnchannels()) == (rate, 1, 1)
            drums.update(wav.readframes(wav.getnframes()))
    result['drums'] = drums.hexdigest()

    effects = hashlib.sha256()
    for rate, signal in [(44100, stereo), (32040, pcm)]:
        for invert in (True, False):
            sound = signal.copy()
            if invert:
                sound[:, 1] = -sound[:, 0]
            wav, target = root / 'sound.wav', root / 'sound.raw'
            render_route_sfx.write_wave(wav, sound, rate)
            for half in (True, False):
                for duration in (None, 0.18345):
                    build_route_sfx.convert_pcm(wav, target, half, duration,
                                                trim_start_samples=3840 if duration else 0)
                    effects.update(target.read_bytes())
    result['md'] = effects.hexdigest()
    return result


with TemporaryDirectory() as path:
    digests = json.dumps(vectors(Path(path)))
if sys.platform != 'emscripten':
    print(digests)

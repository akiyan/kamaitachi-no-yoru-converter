"""Worker-local platform adapters. No filesystem or process outside Pyodide."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile

from js import Object
from pyodide.ffi import to_js
import web_js

import convert
import gg_mml
import mml2vgm
import msx_mml
from pcm import pcm_bridge
import prepare_source
import rom_mml
import rom_song

ROOT = Path(__file__).resolve().parent
ROM = ROOT / 'decoder/original.smc'
COMPILER = ROOT / 'REVISION'  # The file-backed handle to the compiler loaded by the worker.


def compile_vgm(text, output, compiler, rom=None, drums=(), rate=8000, echo=None):
    output = Path(output)
    output.parent.mkdir(exist_ok=True, parents=True)
    if drums:
        rom_mml.render_drums(rom, drums, output.parent, rate, echo=echo)
    samples = {d[4]: (output.parent / d[4]).read_bytes() for d in drums}
    web_js.detail('楽譜をコンパイル中', 0, 0, '')
    result = web_js.compile(text, to_js(samples, dict_converter=Object.fromEntries))
    if result.ext not in ('.vgm', '.xgm') or ' Errors : 0' not in result.report:
        raise ValueError('mml2vgm compilation failed')
    output.with_suffix(result.ext).write_bytes(result.data.to_bytes())
    return result.report


def install():
    if not mml2vgm.check(COMPILER)[0]:
        raise ValueError('Missing mml2vgm revision')
    sys.path.append(str(ROOT / 'decoder/tools'))
    pcm_bridge.install()
    gg_mml.compile_vgm = msx_mml.compile_vgm = rom_mml.compile_vgm = compile_vgm


def source():
    import spc_js
    import render_sample
    data = ROM.read_bytes()
    if len(data) != 0x300000 or hashlib.sha1(data).hexdigest() != prepare_source.SUPPORTED_SHA1:
        raise ValueError('Unsupported input')

    samples = 0

    def trace(rom, logical, seconds, tools=None, clock='render', control=None, controls=()):
        nonlocal samples
        samples = 0
        events = spc_js.trace(logical, seconds, clock, control, json.dumps(controls))
        web_js.detail('楽譜を作成中', 0, 0, '')
        return json.loads(events)

    def echo(rom, logical, tools=None, control=None, seconds=2.5):
        return json.loads(spc_js.echo(logical, control, seconds))

    def sample(rom, sample_id, pitch, adsr1=None, adsr2=None, gain=None, seconds=2., echo=None):
        nonlocal samples
        pcm = spc_js.sample(sample_id, pitch, adsr1, adsr2, gain, seconds, json.dumps(echo)).to_py().tolist()
        samples += 1
        web_js.detail('音色を変換中', samples, 0, '件')
        return pcm

    render_sample.render_sample = sample
    rom_song.trace = trace
    rom_song.echo_of = echo


def write(target, kind):
    with tempfile.TemporaryDirectory() as temp:
        if kind == 'playlist':
            import album
            result = album.build(ROM.read_bytes(), target, Path(temp), COMPILER, web_js.notify)
        else:
            import story
            result = story.build(ROM, target, Path(temp), COMPILER, web_js.notify, web_js.detail)
        (ROOT / 'result').write_bytes(result)

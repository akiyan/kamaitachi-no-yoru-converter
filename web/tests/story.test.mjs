import {readFileSync} from 'node:fs';
import test from 'node:test';
import {fileURLToPath} from 'node:url';
import {loadPyodide} from 'pyodide';

test('story conversion reports work and only shares a decoded graph within one job', async () => {
  const runtime = new URL('../public/runtime/', import.meta.url);
  const py = await loadPyodide({indexURL: fileURLToPath(new URL('python/', runtime))});
  await py.loadPackage(['numpy', 'pillow']);
  py.unpackArchive(new Uint8Array(readFileSync(new URL('conversion.zip', runtime))), 'zip');
  py.runPython(`
import json, sys, tempfile
from contextlib import ExitStack
from types import SimpleNamespace
from pathlib import Path
import story, convert, prepare_source

# Two synthetic, cyclic nodes. Revisited targets must not inflate either pass.
with story.decoder_workspace(convert.ROOT / 'decoder/tools'):
    sys.modules.update(scenario_render=SimpleNamespace(), script_parser=SimpleNamespace(),
                       script_graph=SimpleNamespace(_train_bigram=lambda rom: None))
    import export_scenario_ir as scenario
    def node(rom, bank, address, buffer, *args):
        item = dict(id=scenario.node_id(bank, address, buffer), termination='jump',
                    events=[], qa=dict(suspect_readability=False))
        return item, [(bank, address ^ 1, buffer, 'jump', None)]
    scenario.ROOTS = [dict(ready=(1, 2, 3), role='start', packed_cursor='', writer='')]
    scenario.decode_node = node
    calls = []
    graph = scenario.export(b'', 100, lambda *args: calls.append(args))
    assert graph == scenario.export(b'', 100)
    assert calls == [(0, 0), (1, 0), (2, 0), (0, 2), (1, 2), (2, 2)]

    import decompress_backgrounds as bg
    bg.GFX_PTR_COUNT = 2
    bg.load_rom = lambda path: b''
    bg.decompress_tilemaps = lambda rom, n: [(n, b'', {})] * (n + 1)
    bg.decompress_tileset = lambda rom, n: (n, b'', {})
    with tempfile.TemporaryDirectory() as tmp, story.replace(sys, argv=['test', '--out', tmp]):
        calls.clear()
        bg.main(lambda *args: calls.append(args))
        assert calls == [(n, 4) for n in range(5)]

# Planning for text is not conversion. Only count the picture groups that need fitting.
scene = convert.gg_scene
def build_scene():
    scene.plans()
    return [scene.fit(i) for i in (1, 2)]
def check_progress(rom, output, **kwargs):
    scene.plans()
    assert not calls
    assert scene.build() == [1, 2]
    raise ReadersChecked

class ReadersChecked(Exception):
    pass

states = [(b, (), None) for b in (1, 1, scene.RED_NOISE, 2)]
with story.replace(scene, plans=lambda: (states, [], set()), fit=lambda i: i, build=build_scene), \
     story.replace(convert, convert=check_progress), tempfile.TemporaryDirectory() as tmp:
    calls.clear()
    try:
        story.build(None, 'gg', Path(tmp), None, lambda *args: None, lambda *args: calls.append(args))
    except ReadersChecked:
        pass
    assert calls == [('画面の色を調整中', n, 2, '件') for n in range(3)]

# Count MD profile art as well as route pictures, and preserve MSX picture order.
import build_route_backgrounds as bg
figures = convert.msx_scene.msx_figures
def backgrounds(route, source, assets, art, extra):
    return [bg.gen.dedup_tiles(pic) for pic in [*bg.picture_ids(route), *extra]]
with ExitStack() as stack:
    def patch(module, **values):
        stack.enter_context(story.replace(module, **values))
    patch(convert, backgrounds=backgrounds)
    patch(bg, picture_ids=lambda route: [1, 3])
    patch(bg.gen, dedup_tiles=lambda pic: pic)
    patch(figures, build=lambda source, rom, ways, used, blinds: list(used))
    for target in ('md', 'msx'):
        calls.clear()
        story.picture_progress(target, patch, lambda label, n, total, unit: calls.append((n, total)))
        if target == 'md':
            assert convert.backgrounds(None, None, None, extra=[2]) == [1, 3, 2]
        else:
            assert figures.build(None, None, None, [1, 3, 2]) == [1, 3, 2]
        assert calls == [(n, 3) for n in range(4)]

def check_readers(rom, output, *, target, jobs, mml2vgm):
    decoder = prepare_source.json
    assert decoder.ir is None
    graph = decoder.ir = {'nodes': []}
    assert decoder.loads(decoder.marker) is graph
    source = output / 'source'
    route = source / 'route/route.json'
    marker = source / 'docs/scenario/scenario_ir_v000.json'
    route.parent.mkdir(parents=True)
    marker.parent.mkdir(parents=True)
    route.write_text(json.dumps({'events': [], 'branches': []}))
    marker.write_text(decoder.marker)
    convert.gg_route.prepare(source)
    assert convert.json.loads(route.read_text())['working_bits'] == []
    assert convert.gg_text.json.loads(marker.read_text()) is graph
    assert convert.json.loads(marker.read_text()) is graph
    assert convert.json.dumps(graph, indent=2) == json.dumps(graph, indent=2)
    raise ReadersChecked  # Stop before assembly and exercise cleanup on error.

with story.replace(convert, convert=check_readers):
    for target in ('gg', 'msx'):
        with tempfile.TemporaryDirectory() as tmp:
            try:
                story.build(None, target, Path(tmp), None, None)
            except ReadersChecked:
                pass
            else:
                raise AssertionError('Expected an interrupted conversion')
        for module in (convert, prepare_source, convert.gg_route, convert.gg_text):
            assert module.json is json
`);
});

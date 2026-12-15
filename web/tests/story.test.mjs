import {readFileSync} from 'node:fs';
import test from 'node:test';
import {fileURLToPath} from 'node:url';
import {loadPyodide} from 'pyodide';

test('GG and MSX2 route checks share the decoded graph without retaining it across jobs', async () => {
  const runtime = new URL('../public/runtime/', import.meta.url);
  const py = await loadPyodide({indexURL: fileURLToPath(new URL('python/', runtime))});
  await py.loadPackage(['numpy', 'pillow']);
  py.unpackArchive(new Uint8Array(readFileSync(new URL('conversion.zip', runtime))), 'zip');
  py.runPython(`
import json, tempfile
from pathlib import Path
import story, convert, prepare_source

class ReadersChecked(Exception):
    pass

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

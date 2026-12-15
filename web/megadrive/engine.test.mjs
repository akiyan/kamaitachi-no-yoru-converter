// node --test megadrive/engine.test.mjs after build.py. No source ROM required.
import test from 'node:test';
import {readFile} from 'node:fs/promises';
import {loadPyodide} from 'pyodide';
import {init} from './out/runtime/bridge.mjs';

test('local m68k compilation, resource witnesses and mapper selection', async () => {
  const py = await loadPyodide();
  py.registerJsModule('m68k_js', await init(py.FS, readFile));
  py.FS.mkdir('out');
  for (const path of ['engine.py', 'out/sdk.zip']) {
    py.FS.writeFile(path, await readFile(new URL(path, import.meta.url)));
  }
  py.runPython(`
from pathlib import Path
import engine, zipfile

assert b'port_heap_need' in engine.main_source()
for invalid in ['../foo', 'a;b', 'a\\n.incbin']:
    try:
        engine.resource_assembly([invalid])
    except ValueError:
        pass
    else:
        raise AssertionError('accepted invalid symbol')
src = b'''
#include <genesis.h>
#include "resources.h"
#include "port_title/title_img.h"
extern const u32 port_compiled_font_bytes;
volatile u32 marker = 0x11223344;
volatile u32 seen;
int main(bool hardReset) {
    seen = port_compiled_font_bytes + marker + bgm01[0] + title[0];
#ifdef PORT_EVERDRIVE_SSF
    seen++;
#endif
    while (1) SYS_doVBlankProcess();
}
'''
# Keep the actual textfb.c and startup, replace only the units requiring
# generated story headers. All inputs and outputs stay within Pyodide MEMFS.
with zipfile.ZipFile(engine.SDK) as sdk, zipfile.ZipFile('test.zip', 'w') as fixture:
    for path in sdk.namelist():
        assert path.endswith(('.o', '.a', '.ld', '.h', '.c'))
        assert b'/home/' not in sdk.read(path)
        if path not in ('src/main.c', 'src/profile.c', 'src/credits.c'):
            fixture.writestr(path, sdk.read(path))
    fixture.writestr('src/main.c', src)
engine.SDK = Path('test.zip')
work = Path('build')
(work / 'src/port_title').mkdir(parents=True)
(work / 'res').mkdir()
(work / 'src/port_title/title_img.h').write_text('extern const u8 title[];\\n')
(work / 'src/port_title/title_img.c').write_text('const unsigned char title[] = {5};\\n')
for mapper, size, header in [('sega', 24, b'SEGA MEGA DRIVE '), ('everdrive-ssf', 48, b'SEGA SSF        ')]:
    resources = {'font12_1bpp': bytes(range(size)), 'font12_idx': bytes(8),
                 'font12_w': bytes(3), 'bgm01': bytes(range(256))}
    (work / 'res/resources.h').write_text(''.join(
        f'extern const u8 {name}[{len(data)}];\\n' for name, data in resources.items()))
    engine.link(work, mapper, resources)
    rom = (work / 'out/rom.bin').read_bytes()
    syms = {name: int(addr, 16) for addr, _, name in map(str.split, (work / 'out/symbol.txt').read_text().splitlines())}
    assert rom[256:272] == header and syms['_etext'] < syms['_stext'] and syms['_bend'] >= 0xe0ff0000
    end = syms['_stext'] + syms['_sdata']
    assert len(rom) == (end + 131071) // 131072 * 131072 and not any(rom[end:])
    check = 0
    for i in range(0, end, 2):
        check ^= int.from_bytes(rom[i:i+2], 'big')
    assert check == 0
    assert syms['bgm01'] % 256 == 0
    def at(symbol, length):
        addr = syms[symbol]
        if addr >= 0xe0ff0000:
            addr += syms['_stext'] - 0xe0ff0000
        return rom[addr:addr+length]
    assert at('marker', 4) == bytes.fromhex('11223344')
    assert int.from_bytes(at('port_compiled_font_bytes', 4), 'big') == size == syms['font12_1bpp_size']
    for name, data in resources.items():
        assert at(name, len(data)) == data
`);
});

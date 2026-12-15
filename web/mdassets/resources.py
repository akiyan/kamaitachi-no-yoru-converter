"""The subset of SGDK rescomp used by the story engine, in link order."""
import re
import shlex

FONT_ALIGNMENT = {'font12_1bpp': 2, 'font12_idx': 2, 'font12_w': 1}


def _resources(res, stem, compress):
    guard = f'_RES_{stem.upper()}_H_'
    header = ['#include <genesis.h>', '', f'#ifndef {guard}', f'#define {guard}', '']
    metadata = []
    resources = {}
    for line in (res / f'{stem}.res').read_text().splitlines():
        if not line.strip() or line.lstrip().startswith('//'):
            continue
        kind, name, filename, *args = shlex.split(line)
        if name in resources:
            raise ValueError(f'Duplicate resource name: {name}')
        # SGDK's built-in debug font isn't used by the engine. It is not a
        # converted resource; leave its declaration for the compiler.
        if (kind == 'TILESET' and name == 'debug_font8' and filename == '../vendor/sgdk/res/image/font_default.png'
                and args == ['NONE', 'NONE']):
            metadata.append(f'extern const TileSet {name};')
            continue
        path = res / filename
        if not path.resolve().is_relative_to(res.resolve()):
            raise ValueError(f'Invalid resource path: {filename}')
        if kind == 'XGM2' and re.fullmatch(r'bgm[0-9]+', name) and not args:
            data = compress(path.read_bytes())
            alignment = 256
        elif kind == 'BIN':
            pcm = re.fullmatch(r'port_pcm_resource_[0-9]+', name)
            alignment = 256 if pcm else FONT_ALIGNMENT.get(name)
            if not alignment or args != [str(alignment), str(alignment), '0', 'NONE' if pcm else '0', 'FALSE']:
                raise ValueError(f'Unsupported binary format: {line}')
            data = path.read_bytes()
        else:
            raise ValueError(f'Unsupported MD resource: {line}')
        data += bytes(-len(data) % alignment)
        header.append(f'extern const u8 {name}[{len(data)}];')
        resources[name] = data
    header += metadata + ['', f'#endif // {guard}', '']
    (res / f'{stem}.h').write_text('\n'.join(header))
    return resources


def pack(res, compress):
    """Keep near fonts, near effects and far XGM2 separate like SGDK's linker script."""
    main = _resources(res, 'resources', compress)
    effects = _resources(res, 'sfx', compress)
    if main.keys() & effects.keys():
        raise ValueError('Duplicate MD resource')
    songs = {name: main.pop(name) for name in list(main) if name.startswith('bgm')}
    return {**main, **effects, **songs}

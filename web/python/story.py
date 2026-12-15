"""Run the converter's complete single-machine pipeline in the worker's RAM disk."""
from concurrent.futures import Future
from contextlib import ExitStack, chdir, contextmanager, redirect_stdout
import gc
import importlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import convert
import md_music
import prepare_source
import render_route_sfx


class Serial:
    """The outer Web Worker owns the CPU. No nested processes or shared memory."""
    def __init__(self, workers):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    map = staticmethod(map)

    def submit(self, fn, *args, **kwargs):
        future = Future()
        future.set_result(fn(*args, **kwargs))
        return future


@contextmanager
def replace(module, **bindings):
    previous = {key: getattr(module, key) for key in bindings}
    try:
        vars(module).update(bindings)
        yield
    finally:
        vars(module).update(previous)


class Decoder:
    # Avoid expanding the entire scenario graph into indented JSON and then a
    # second object graph on wasm32. Keep the route as real, compact JSON: the
    # builders reread it independently and the MD layout hashes its bytes.
    marker = 'worker:scenario-ir'
    ir = None
    scripts = {'export_font.py': 'フォント', 'export_scenario_ir.py': 'シナリオ',
               'decompress_backgrounds.py': '背景', 'render_backgrounds.py': '背景画像',
               'decompress_silhouettes.py': '人物', 'render_silhouettes.py': '人物画像'}

    def __init__(self, progress, keep, detail=None):
        self.progress, self.keep, self.detail = progress, keep, detail

    def run(self, argv, *, cwd, stdout, stderr, check):
        script = Path(argv[1])
        if not check or argv[0] != sys.executable or script.parent != cwd / 'tools':
            raise ValueError('Unexpected decoder command')
        self.progress(self.scripts[script.name] + 'を読み込み中')

        def report(done, total):
            if script.name == 'export_scenario_ir.py':
                label = 'シナリオを展開中' if total else '分岐を探索中'
            else:
                operation = '描画' if script.stem.startswith('render_') else '展開'
                label = self.scripts[script.name] + 'を' + operation + '中'
            self.detail(label, done, total, '件')

        # Only add this directory once prepare_source has populated it. An
        # earlier SDK import can otherwise cache a missing directory in sys.path.
        importlib.invalidate_caches()
        with decoder_workspace(script.parent), chdir(cwd), redirect_stdout(stdout), replace(sys, argv=argv[1:]):
            tool = importlib.import_module(script.stem)
            progress = report if self.detail is not None else None
            if script.name == 'export_font.py':
                tool.main()
                return
            if script.name != 'export_scenario_ir.py':
                tool.main(progress=progress)
                return
            ir = tool.export(tool.load_rom(), 100000, progress=progress)
            if ir['statistics']['token_limit_node_count'] or ir['validation']['missing_targets']:
                raise ValueError('Incomplete scenario graph')
            self.ir = ir
            path = cwd / 'docs/scenario/scenario_ir_v000.json'
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self.marker)

    def loads(self, text):
        if text != self.marker:
            return json.loads(text)
        if self.ir is None:
            raise ValueError('Scenario graph no longer available')
        result = self.ir
        if not self.keep:
            self.ir = None
        return result

    @staticmethod
    def dumps(obj, **kwargs):
        return json.dumps(obj, separators=(',', ':'))


@contextmanager
def decoder_workspace(directory):
    # romlib and its importers bind the path relative to their own __file__.
    # Do not retain a previous job's paths or replace the audio adapters.
    names = [p.stem for p in (convert.ROOT / 'decoder/tools').glob('*.py') if p.stem != 'render_sample']
    previous = {k: sys.modules.pop(k) for k in names if k in sys.modules}
    with replace(sys, path=[str(directory), *sys.path]):
        try:
            yield
        finally:
            for name in names:
                sys.modules.pop(name, None)
            sys.modules.update(previous)


def picture_progress(target, patch, detail):
    """Count completed picture groups, not retries, palette candidates or animation frames."""
    label = {'md': '背景をタイル化中', 'gg': '画面の色を調整中', 'msx': '人物と背景を合成中'}[target]
    total = done = 0

    def start(size):
        nonlocal total, done
        total, done = size, 0
        detail(label, done, total, '件')

    def advance():
        nonlocal done
        done += 1
        detail(label, done, total, '件')

    def counted(fn):
        def run(*args, **kwargs):
            result = fn(*args, **kwargs)
            advance()
            return result
        return run

    if target == 'gg':
        scene = convert.gg_scene
        plans, build_scene = scene.plans, scene.build

        def plan(*args, **kwargs):
            states, shown, snowy = plans(*args, **kwargs)
            # Each group except the generated noise goes through fit once.
            start(len({b for b, _, _ in states} - {scene.RED_NOISE}))
            return states, shown, snowy

        def build(*args, **kwargs):
            # The text stage also plans scenes, but doesn't fit them.
            with replace(scene, plans=plan, fit=counted(scene.fit)):
                return build_scene(*args, **kwargs)
        patch(scene, build=build)
    elif target == 'md':
        import build_route_backgrounds as bg
        backgrounds, picture_ids = convert.backgrounds, bg.picture_ids

        def build(route_path, decode, output, background_art=None, extra=()):
            def ids(route):
                pictures = picture_ids(route)
                start(len(pictures) + len(extra))
                return pictures
            # gen.process can run twice for one picture. Only the chosen tiles are deduplicated.
            with replace(bg, picture_ids=ids), replace(bg.gen, dedup_tiles=counted(bg.gen.dedup_tiles)):
                return backgrounds(route_path, decode, output, background_art, extra)
        patch(convert, backgrounds=build)
    else:
        figures = convert.msx_scene.msx_figures
        build_figures = figures.build

        def pictures(used):
            start(len(used))
            for picture in used:
                yield picture
                advance()

        def build(source, rom, ways, pictures_used, blinds=None):
            return build_figures(source, rom, ways, pictures(pictures_used), blinds)
        patch(figures, build=build)


def build(rom, target, temp, compiler, notify, detail=None):
    output = temp / 'conversion'
    steps = {
        'md': [(convert, 'md_songs', '楽曲'), (convert, 'backgrounds', '背景'),
               (convert, 'silhouettes', '人物'), (convert, 'record', '効果音'),
               (convert, 'sound_effects', 'PCM'), (convert, 'build_md', 'ROM')],
        'gg': [(convert.gg_music, 'build_rom', '楽曲'), (convert.gg_sfx, 'build', '効果音'),
               (convert.gg_text, 'build', '本文'), (convert.gg_scene, 'build', '画面'),
               (convert.gg_rom, 'build', 'ROM')],
        'msx': [(convert.msx_scene, 'build', '画面'), (convert.msx_music, 'build', '楽曲'),
                (convert.msx_sfx, 'build', '効果音'), (convert.msx_rom, 'build', 'ROM')],
    }[target]
    count = 0

    def progress(label):
        nonlocal count
        notify(label, count, len(Decoder.scripts) + len(steps))
        count += 1

    def stage(fn, label):
        def run(*args, **kwargs):
            progress(label + 'を変換中')
            return fn(*args, **kwargs)
        return run

    def numbered(fn, label, unit=''):
        number = 0

        def run(*args, **kwargs):
            nonlocal number
            number += 1
            notify(f'{label}（{number}{unit}）', count - 1, len(Decoder.scripts) + len(steps))
            return fn(*args, **kwargs)
        return run

    # Both Z80 builders can reread the scenario for route preparation and
    # coverage checks. MD only needs it when preparing the source.
    decoder = Decoder(progress, target in ('gg', 'msx'), detail)
    with ExitStack() as stack:
        def patch(module, **bindings):
            stack.enter_context(replace(module, **bindings))

        patch(prepare_source, subprocess=SimpleNamespace(run=decoder.run, STDOUT=-2), json=decoder)
        if decoder.keep:
            patch(convert.gg_route, json=decoder)
            patch(convert.gg_text, json=decoder)
            patch(convert, json=SimpleNamespace(loads=decoder.loads, dumps=json.dumps))
        for module in (convert.gg_scene, convert.gg_sfx, render_route_sfx):
            patch(module, ProcessPoolExecutor=Serial)
        patch(convert, source_state=lambda: dict(head=None, status=''))
        music, trace, compile_song = {
            'md': (md_music, '_traced', '_song'), 'gg': (convert.gg_music, '_rom_trace', '_rom_song_vgm'),
            'msx': (convert.msx_music, '_trace', '_song'),
        }[target]
        patch(music, **{trace: numbered(getattr(music, trace), '楽曲を解析中', '曲目'),
                        compile_song: numbered(getattr(music, compile_song), '楽曲を変換中', '曲目')})
        patch(render_route_sfx, _job=numbered(render_route_sfx._job, '効果音を変換中'))
        patch(convert.gg_sfx, _trace_job=numbered(convert.gg_sfx._trace_job, '効果音を解析中'))
        if target == 'msx':
            patch(convert.msx_sfx, design=numbered(convert.msx_sfx.design, '効果音を変換中'))
        if detail is not None:
            picture_progress(target, patch, detail)
        if target == 'md':
            from mdassets import build as build_md
            # Host-only git/make/java probes are replaced by the pinned Web SDK.
            patch(convert, sgdk_problems=list, missing_tools=list, build_md=build_md)
        for module, name, label in steps:
            patch(module, **{name: stage(getattr(module, name), label)})
        convert.convert(rom, output, target=target, jobs=1, mml2vgm=compiler)
    gc.collect()
    return (output / 'build' / {'md': 'rom.bin', 'gg': 'rom.gg', 'msx': 'rom.rom'}[target]).read_bytes()

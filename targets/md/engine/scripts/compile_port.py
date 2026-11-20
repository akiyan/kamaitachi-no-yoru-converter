#!/usr/bin/env python3
"""Compile a bounded SFC IR slice directly to runtime data for save/resume validation.

This is the M1 ski-scene slice, not the full early-solution route compiler. Original glyph
codes and cursors remain in the source map. Display uses original glyph IDs through renderer transport slots; no human
script/DSL is generated or reparsed.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from port_font import SourceFont

NODES = ("n_05_fe6c_0054", "n_05_ff2c_03f4")
OPS = dict(BG=0, FADEIN=1, CUT=2, FADEOUT=3, BGM=4, BGMSTOP=5, BGMFADE=6,
           WAIT=7, TEXT=8, RESTART=9, SILHOUETTE=10, UNSILHOUETTE=11, LABEL=12,
           CLEAR=13, ONTYPED=14, SNOWSTART=15, SNOWSTOP=16, SFX=17, GOTO=18,
           TEXTCONT=19, SFX_SYNC=20, KEYWAIT=21, DEMOWAIT=22, END=23, BGMFADEIN_FRAMES=24, BGMFADEOUT_FRAMES=25, PORT_SFX_PLAY=26, PORT_SFX_STOP=27, PORT_CURY=28, PORT_FLASH=29, PORT_LUMA=30, PORT_SFX_WAIT=31, PORT_CHOICE=32, PORT_BGM_LEVEL=33, PORT_BGM_TARGET=34, PORT_BGM_RAMP=35, PORT_BLANK=36, PORT_STRETCH=37)
PUNCT = dict(zip(range(0x1058, 0x1062), "。」』、！？！？「『"))
MENU = "Ａ　つづきから\nＢ　はじめから"
NEW_MENU = "Ａ　はじめから"
BAD_MENU = "セーブデータを読み込めません\nＢ　はじめから"


def key(cursor, context=1):
    values = [context, cursor["bank"], cursor["address"], cursor["bit_buffer"]]
    if not (0 <= values[0] < 2**32 and 0 <= values[1] < 256 and
            0 <= values[2] <= 65535 and 0 <= values[3] <= 65535):
        raise ValueError("invalid source cursor")
    return values


def extract(ir):
    if ir.get("format") != "kamaitachi-sfc-scenario-ir" or ir.get("version") != 0:
        raise ValueError("unsupported scenario IR")
    nodes = {n["id"]: n for n in ir["nodes"]}
    pages, deferred = [], []
    text, sources, runs = "", [], []
    hidden = False
    quote = 0
    suppress = False

    def flush():
        nonlocal text, sources, runs
        if text.strip():
            while runs and isinstance(runs[-1], str) and not runs[-1].rstrip("\n"):
                runs.pop()
            pages.append(dict(key=key(sources[0]["cursor"]), text=text.rstrip("\n"),
                              source=sources, runs=runs.copy(), scene=dict(bg=0, bgm=3, snow=0, silhouettes=[])))
        text, sources, runs = "", [], []

    for node_id in NODES:
        for event in nodes[node_id]["events"]:
            if event["op"] == "text":
                if not hidden:
                    if len(event["glyph_codes"]) != len(event["text"]):
                        raise ValueError("annotated text/glyph count mismatch")
                    sources.append(dict(cursor=event["source_ready_cursor"], glyph_codes=event["glyph_codes"]))
                    text += event["text"]
                    runs.append(event["glyph_codes"])
                continue
            token = event["token"]
            if token == 0x1024:
                flush()
                hidden = True
            elif token == 0x1025:
                flush()
                hidden = False
            elif hidden:
                continue
            elif token in (0x101B, 0x101C):
                sources.append(dict(cursor=event["source_ready_cursor"], control=token))
                name = "透" if token == 0x101B else "真理"
                text += name
                runs.append(name)
            elif token in PUNCT:
                sources.append(dict(cursor=event["source_ready_cursor"], control=token))
                if token == 0x1059: quote &= ~1
                if token == 0x105A: quote &= ~2
                if token == 0x1060: quote |= 1
                if token == 0x1061: quote |= 2
                text += PUNCT[token]
                runs.append(PUNCT[token])
                if not suppress and not quote and token in (0x1058, 0x1059, 0x105C, 0x105D):
                    text += "\n"
                    runs.append("\n")
                if token not in (0x105E, 0x105F): suppress = False
            elif token in (0x1002, 0x1003):
                suppress = True
            else:
                # Explicitly report the effects/flow not covered by the M1 slice.
                deferred.append(dict(node=node_id, token=token, name=event.get("name"),
                                     cursor=event["source_ready_cursor"]))
        flush()
    ids = [tuple(p["key"]) for p in pages]
    if len(ids) != len(set(ids)): raise ValueError("duplicate resume identity")
    return pages, deferred


def encode(text):
    return '"' + ''.join(f"\\x{b:02x}" for b in text.encode("shift_jis")) + '"'


def glyphs(text):
    for char in text:
        if char == "\n": continue
        b = char.encode("shift_jis")
        if len(b) != 2: raise ValueError(f"unsupported display character {char!r}")
        lead, trail = b
        li = lead - 0x81 if lead <= 0x9F else 31 + lead - 0xE0
        ti = trail - 0x40 if trail <= 0x7E else 63 + trail - 0x80
        yield li * 188 + ti


def compile_ir(ir_path, header, used_path, prefix=False, backgrounds=None, silhouettes=None, audio=None,
               title_art=None, title_source=None):
    ir = json.loads(ir_path.read_text())
    audio_config = json.loads(audio.read_text()) if audio else None
    route_mode = ir.get("format") == "kamaitachi-resolved-route"
    source_sha1 = ir.get("source_sha1") if route_mode else ir.get("source", {}).get("rom_sha1")
    if source_sha1 != "4c8f357bd86f9ed909d6a89afb0dbe74913fb333":
        raise ValueError("unsupported SFC source revision; resume identities require an explicit namespace")
    if route_mode:
        if not backgrounds or prefix: raise ValueError("Resolved route needs backgrounds and no synthetic prefix")
        from port_route import extract as extract_route
        pages, deferred, route_program, route_pcs = extract_route(ir, json.loads(backgrounds.read_text()), OPS, PUNCT, key, json.loads(silhouettes.read_text()) if silhouettes else None, audio_config)
    else:
        pages, deferred = extract(ir)
    if prefix:
        pages.insert(0, dict(key=[0xFFFFFFFF, 0, 0, 0], text="再開位置の検証", source=[],
                             runs=["再開位置の検証"], scene=dict(bg=0, bgm=3, snow=0, silhouettes=[])))
    font = SourceFont(header.parent.parent, MENU + NEW_MENU + BAD_MENU + "透真理再開位置の検証" + "".join(PUNCT.values()))
    lines = ["#ifndef _SCRIPT_H_", "#define _SCRIPT_H_", '#include "savegame.h"',
             "#define NVL_PORT_SAVE 1", f"#define NVL_SKIP_TITLE {int(title_art is None and title_source is None)}",
             "#define NVL_SKIP_INTRO 1",
             '#define NVL_FONT_NAME "kamaitachi"']
    title_music = None
    if title_art is not None or title_source is not None:
        # User artwork replaces the converted source title when both are available.
        title_input = ['--art-dir', str(title_art)] if title_art is not None else ['--source-dir', str(title_source)]
        subprocess.run([sys.executable, str(Path(__file__).with_name('gentitle.py')), *title_input,
                        '--output-dir', str(header.parent / 'port_title'), '--symbol-prefix', 'port_'], check=True)
        lines.append('#define PORT_TITLE 1')
        title_music = 1 if title_art is not None else json.loads((title_source / 'title.json').read_text())['music']
    resource = header.parent.parent / 'res/resources.res'
    if resource.is_file():
        from gen_port_snow import HEAVY_FRAME_BYTES, HEAVY_FRAMES, LIGHT_FRAMES, build as build_snow
        build_snow(resource.parent)
        snow_bins = ('BIN snow_tiles ', 'BIN snow_mid_tiles ', 'BIN port_snow_light ', 'BIN port_snow_heavy ')
        contents = [line for line in resource.read_text().splitlines() if not line.startswith(snow_bins)]
        contents.extend(f'BIN port_snow_{mode} "port_snow_{mode}.bin" 32 32 0 NONE FALSE'
                        for mode in ('light', 'heavy'))
        resource.write_text('\n'.join(contents) + '\n')
        lines += [f'#define PORT_SNOW_LIGHT_FRAMES {LIGHT_FRAMES}',
                  f'#define PORT_SNOW_HEAVY_FRAMES {HEAVY_FRAMES}',
                  f'#define PORT_SNOW_HEAVY_FRAME_BYTES {HEAVY_FRAME_BYTES}']
    if audio_config:
        tracks = sorted(set(audio_config['bgm'].values()))
        # Art titles keep their earlier track number; source titles name the original sound.
        track = title_music if title_art is not None else audio_config['bgm'].get(str(title_music))
        if title_music is not None and track in tracks:
            lines.append(f'#define PORT_TITLE_BGM {track}')
        lines += ['#define PORT_BGM_CASES ' + ' '.join(f'case {i}: return bgm{i:02d};' for i in tracks)]
        contents = [line for line in resource.read_text().splitlines() if not line.startswith('XGM2 ')]
        if 'bgm_files' not in audio_config:
            raise ValueError('Link prepared music into audio.json before compiling')
        import hashlib, shutil
        for i in tracks:
            entry = audio_config['bgm_files'][str(i)]
            name = entry['file']
            if Path(name).name != name: raise ValueError('Invalid VGM basename')
            source = audio.parent / 'bgm' / name
            if hashlib.sha256(source.read_bytes()).hexdigest() != entry['sha256']:
                raise ValueError('VGM hash mismatch')
            target = resource.parent / 'port_bgm' / name
            target.parent.mkdir(exist_ok=True)
            shutil.copy2(source, target)
            contents.append(f'XGM2 bgm{i:02d} "port_bgm/{name}"')
        resource.write_text('\n'.join(contents)+'\n')
    effects = (audio_config or {}).get('sfx', [])
    if effects:
        import shutil
        pcm_out = header.parent.parent / 'res/port_pcm'
        pcm_out.mkdir(exist_ok=True)
        resources = {}
        for effect in effects:
            filename = effect['file']
            if Path(filename).name != filename: raise ValueError('Invalid PCM basename')
            source = audio.parent / 'pcm' / filename
            data = source.read_bytes()
            import hashlib
            if hashlib.sha256(data).hexdigest() != effect['sha256'] or len(data) != effect['bytes']:
                raise ValueError('PCM resource hash/size mismatch')
            if len(data) % 256: raise ValueError('Unaligned PCM size')
            shutil.copy2(source, pcm_out / filename)
            if filename not in resources: resources[filename] = f'port_pcm_resource_{len(resources)}'
        (header.parent.parent/'res/sfx.res').write_text(''.join(
            f'BIN {symbol} "port_pcm/{name}" 256 256 0 NONE FALSE\n' for name,symbol in resources.items()))
        lines += ['#include "sfx.h"', f'#define PORT_SFX_COUNT {len(effects)}',
                  'typedef struct { const unsigned char *data; unsigned long size, loop_offset; unsigned short half, loop, ambience, transition, marker_min_frames, marker_count, switch_delay, switch_period, switch_count, switch_first; const unsigned short *markers, *switch_points; unsigned short release_parent, release_count, release_bytes; const unsigned long *release_phases; } PortSfx;']
        for i,effect in enumerate(effects):
            markers=effect.get('marker_frames',[])
            if any(not isinstance(m,int) or not 0 < m < 65536 for m in markers) or markers!=sorted(set(markers)):
                raise ValueError('SFX markers must be strictly increasing frame offsets')
            if markers:lines.append(f'static const unsigned short PORT_MARKERS_{i}[] = {{'+','.join(map(str,markers))+'};')
            points = effect.get('switch_points_16', [])
            if any(not isinstance(point, int) or not 0 < point < 65536 for point in points) or points != sorted(set(points)):
                raise ValueError('Switch points must be strictly increasing 1/16-frame offsets')
            if points: lines.append(f'static const unsigned short PORT_SWITCH_POINTS_{i}[] = {{'+','.join(map(str,points))+'};')
            phases = effect.get('release_phases', [])
            if phases:
                lines.append(f'static const unsigned long PORT_RELEASE_PHASES_{i}[] = {{'+','.join(map(str,phases))+'};')
        lines.append('static const PortSfx PORT_SFX[] = {')
        for i,effect in enumerate(effects):
            symbol = resources[effect['file']]
            markers=effect.get('marker_frames',[])
            pointer=f'PORT_MARKERS_{i}' if markers else '0'
            offset = effect.get('loop_offset_bytes', 0)
            delay = effect.get('switch_delay_frames', 0)
            period = effect.get('switch_period_16', 0)
            points = effect.get('switch_points_16', [])
            first = effect.get('switch_first_frames', 0)
            point_pointer = f'PORT_SWITCH_POINTS_{i}' if points else '0'
            slot = 2 if effect.get('ambience_layer') else int(effect.get('ambience', effect['loop']))
            phases = effect.get('release_phases', [])
            release_parent = effect.get('release_parent', 0)
            release_bytes = effect.get('release_bytes', 0)
            phase_pointer = f'PORT_RELEASE_PHASES_{i}' if phases else '0'
            if phases:
                slot = effect['release_slot']
            if phases and (not 0 <= release_parent < i or release_bytes % 256
                           or slot not in (0, 1, 2)
                           or release_bytes * len(phases) != effect['bytes']
                           or not 0 < release_bytes < 65536
                           or any(not 0 <= phase < effects[release_parent]['bytes'] for phase in phases)
                           or phases != sorted(set(phases)) or effect['loop']):
                raise ValueError('Invalid PCM fade-release bank')
            if slot == 2 and not phases and (not effect['loop'] or effect.get('transition')):
                raise ValueError('Layered SFX must be a base loop or a fade tail')
            if not isinstance(offset, int) or offset < 0 or offset % 256 or offset >= effect['bytes']:
                raise ValueError('Invalid SFX loop offset')
            if offset and (not effect['loop'] or not effect.get('ambience', True) or effect['bytes'] < 2048):
                raise ValueError('SFX intro needs a sufficiently long ambience loop')
            if not isinstance(delay, int) or not 0 <= delay < 65536 or (delay and not effect.get('transition')):
                raise ValueError('Invalid SFX switch delay')
            if not isinstance(period, int) or not 0 <= period < 65536 or bool(period) != bool(points) or (period and not effect.get('transition')):
                raise ValueError('Invalid SFX switch schedule')
            if not isinstance(first, int) or not 0 <= first < 65536 or (first and (not points or first * 16 < points[0])):
                raise ValueError('Invalid SFX first switch time')
            lines.append(f"{{{symbol}, sizeof({symbol}), {offset}, {int(effect['half'])}, {int(effect['loop'])}, {slot}, {int(effect.get('transition',False))}, {effect.get('marker_min_frames',0)}, {len(markers)}, {delay}, {period}, {len(points)}, {first}, {pointer}, {point_pointer}, {release_parent}, {len(phases)}, {release_bytes}, {phase_pointer}}},")
        lines += ['};']
    lines += [f"#define NVL_OP_{name} {value}" for name, value in OPS.items()]
    for name, text in (("PORT_MENU", MENU), ("PORT_NEW_MENU", NEW_MENU), ("PORT_BAD_MENU", BAD_MENU)):
        lines.append(f"#define {name} {encode(text)}")
    for i, page in enumerate(pages):
        lines.append(f"static const char NVL_PAGE{i}[] = {font.encode_runs(page['runs'])};")
    lines += ["static const char *const NVL_PAGES[] = {" + ','.join(f"NVL_PAGE{i}" for i in range(len(pages))) + "};"]
    if route_mode:
        entries = sorted(json.loads(backgrounds.read_text())['resources'], key=lambda e:e['md_id'])
        lines.append('static const unsigned short PORT_BG_LOAD_FRAMES[] = {' + ','.join(str(e.get('source_load_frames',14)) for e in entries) + '};')
    lines.append('typedef struct { const char *const *options; const char *intro; unsigned short count, selected; } PortChoice;')
    for i, page in enumerate(pages):
        if 'choice_options' in page:
            lines.append(f'static const char PORT_INTRO_{i}[] = {font.encode_runs(page["choice_intro_runs"])};')
            for j, runs in enumerate(page['choice_options']):
                lines.append(f'static const char PORT_OPTION_{i}_{j}[] = {font.encode_runs(runs)};')
            lines.append(f'static const char *const PORT_OPTIONS_{i}[] = {{' + ','.join(f'PORT_OPTION_{i}_{j}' for j in range(len(page['choice_options']))) + '};')
    lines.append('static const PortChoice PORT_CHOICES[] = {')
    for i, page in enumerate(pages):
        lines.append(f'{{PORT_OPTIONS_{i}, PORT_INTRO_{i}, {len(page["choice_options"])}, {page["choice_selected"]}}},' if 'choice_options' in page else '{0,0,0,0},')
    lines.append('};')
    program = [OPS["BG"], 0, OPS["BGM"], 3, OPS["FADEIN"], 0]
    resumes = []
    if route_mode:
        program = route_program
        resumes = list(zip(pages, route_pcs))
    else:
        for i, page in enumerate(pages):
            resumes.append((page, len(program)))
            program += [OPS["TEXT"], i]
        program += [OPS["RESTART"], 0]
    lines += ["static const unsigned short NVL_PROG[] = {" + ','.join(map(str, program)) + "};",
              "#define NVL_PROG_LEN (sizeof(NVL_PROG)/sizeof(NVL_PROG[0]))",
              f"#define NVL_PAGE_COUNT {len(pages)}", "#define NVL_LABEL_COUNT 1",
              'static const char *const NVL_LABEL_NAMES[] = {"SFC_IR"};',
              "static const unsigned short NVL_LABEL_PC[] = {0};",
              "typedef struct { const unsigned char *s; unsigned long len; unsigned char half; } NvlSfx;",
              "#define NVL_SFX_COUNT 0", "static const NvlSfx NVL_SFX[] = {{0,0,0}};",
              "typedef struct { ResumeKey key; unsigned short pc, bg, bgm, snow, sil_count, sil[8], ambience, ambience_layer, text_y, palette_mode, bgm_level; } PortResume;",
              "static const PortResume PORT_RESUMES[] = {"]
    for page, pc in resumes:
        scene = page["scene"]
        sils = scene['silhouettes']
        if len(sils) > 8: raise ValueError('Too many active silhouettes')
        lines.append("{{" + ','.join(f"0x{v:08x}UL" for v in page["key"]) +
                     f"}}, {pc}, {scene['bg']}, {scene['bgm']}, {scene['snow']}, {len(sils)}, {{{','.join(map(str,sils)) or '0'}}}, {scene.get('ambience', 65535)}, {scene.get('ambience_layer', 65535)}, {scene.get('text_y', 65535)}, {scene.get('palette_mode', 0)}, {scene.get('bgm_level', 128)}" + "},")
    lines += ["};", "#endif"]
    header.write_text('\n'.join(lines) + '\n')
    font_report = font.write(header.parent.parent / "res")
    used_path.write_text(''.join(f"{g}\n" for g in sorted(font.used)))
    (header.parent.parent / "out/port-source-map.json").write_text(json.dumps(
        dict(format="kamaitachi-md-route" if route_mode else "kamaitachi-md-resume-slice", version=2, pages=pages, deferred=deferred, font=font_report,
             metrics=dict(sfx_play_commands=sum(op == OPS['PORT_SFX_PLAY'] for op in program[::2]), flash_commands=sum(op == OPS['PORT_FLASH'] for op in program[::2])),
             audio_limitations=(audio_config or {}).get('sfx_limitations', []),
             limitations=(["Full route text/background stage; optional OAM silhouettes", "silhouette animation plays once; transition parameters and subtract color are approximate", "MIDI music mapping enabled; rate parameters approximated" if audio else "music temporarily fixed to track 3", "unsupported effects listed explicitly"] if route_mode else ["M1 ski slice only", "existing assets; source glyphs in renderer transport slots", "deferred effects listed explicitly"])),
        ensure_ascii=False, indent=2) + '\n')
    if not effects: (header.parent.parent / "res/sfx.res").write_text('// No SFX in the M1 resume slice.\n')
    print(f"SFC IR: {len(pages)} pages, {len(deferred)} deferred events")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("ir", type=Path)
    p.add_argument("header", type=Path)
    p.add_argument("used_glyphs", type=Path)
    p.add_argument("--prepend-test-page", action="store_true")
    p.add_argument("--backgrounds", type=Path)
    p.add_argument("--silhouettes", type=Path)
    p.add_argument("--audio", type=Path)
    p.add_argument("--title-art", type=Path)
    p.add_argument("--title-source", type=Path, help="title.json directory from the conversion pipeline")
    args = p.parse_args()
    compile_ir(args.ir, args.header, args.used_glyphs, args.prepend_test_page, args.backgrounds,
               args.silhouettes, args.audio, args.title_art, args.title_source)

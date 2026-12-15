#!/usr/bin/env python3
"""Convert a user-supplied SFC ROM into a fixed-route ROM for a target console.

Targets: the Mega Drive (md), in progress the Game Gear (gg, the power-on
logo, copyright, title, bookmarks and name check, the route's text, backgrounds, figures and effects, the
music and sound effects on the PSG and the staff roll so far; docs/gg.md) and, from its
first stages, the MSX2 (msx, the fixed route's text in the source's layout over its pictures so far; docs/msx.md).
Every asset of the Mega Drive's and the Game Gear's builds is decoded from the SFC ROM, music included.
Music: on every target each song is converted from the SFC ROM's own sequences
through mml2vgm (XGM2 on the Mega Drive, the PSG alone on the Game Gear,
MSX-MUSIC and the PSG on the MSX2), so no build fetches anything. The fan-made
MIDI files are gone (2026-11-29).
"""
import argparse
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/md'), str(ROOT / 'converter/gg'),
                str(ROOT / 'converter/msx')]

from prepare_source import prepare  # noqa: E402
from render_route_sfx import record  # noqa: E402
import rom_song  # noqa: E402
from build_route_backgrounds import build as backgrounds  # noqa: E402
from build_title import build as title_screen  # noqa: E402
from build_logo import build as logo_screen  # noqa: E402
from build_profile import build as profile_data  # noqa: E402
from staff_roll import build as staff_roll  # noqa: E402
from build_route_silhouettes import build as silhouettes  # noqa: E402
from build_route_sfx import build as sound_effects  # noqa: E402
from link_route_music import link  # noqa: E402
from md_music import build as md_songs  # noqa: E402
from build_rom import MD_MAPPERS, build as build_md, missing_tools, sgdk_problems, source_state  # noqa: E402
import mml2vgm as mml2vgm_pin  # noqa: E402
import gg_boot  # noqa: E402
import gg_credits  # noqa: E402
import gg_music  # noqa: E402
import gg_profile  # noqa: E402
import gg_route  # noqa: E402
import gg_scene  # noqa: E402
import gg_sfx  # noqa: E402
import gg_snow  # noqa: E402
import gg_text  # noqa: E402
import route_text  # noqa: E402
import luma_tone  # noqa: E402
import extract_route  # noqa: E402
import gg_rom  # noqa: E402
import font_source  # noqa: E402
import msx_music  # noqa: E402
import msx_noise  # noqa: E402
import msx_picture  # noqa: E402
import msx_scene  # noqa: E402
import msx_sfx  # noqa: E402
import msx_front  # noqa: E402
import msx_profile  # noqa: E402
import msx_culprit  # noqa: E402
import profile_source  # noqa: E402
import msx_text  # noqa: E402
import msx_rom  # noqa: E402
import msx_save  # noqa: E402
import msx_figures  # noqa: E402
import msx_snow  # noqa: E402
import msx_particles  # noqa: E402
import msx_blades  # noqa: E402
import msx_wave  # noqa: E402
import msx_credits  # noqa: E402
import msx_shutter  # noqa: E402

TARGETS = ('md', 'gg', 'msx')
# The endings the MSX2 carries besides the main scenario (extract_route.main_scenario): the one where
# Toru is stabbed (2026-12-13, the user: "刺されるルート再開"), by its end node. Every way that ends
# there is kept, from the choice on the route and from the later choices alike.
MSX_ENDINGS = ('n_08_8cce_0001',)


def convert(rom, output, target='md', jobs=2, background_art=None, title_art=None, title=True,
            trace_cache=None, mml2vgm=None, md_mapper='sega'):
    if target not in TARGETS:
        raise ValueError(f'Unsupported target: {target}')
    if output.exists():
        raise ValueError('Use a new output directory; existing results are preserved')
    source = output / 'source'
    if md_mapper not in MD_MAPPERS or (md_mapper != 'sega' and target != 'md'):
        raise ValueError(f'Unsupported Mega Drive mapper {md_mapper!r} for {target}')
    # The machine's tools are checked first: the Mega Drive's engine build is the last stage, half an
    # hour in, and every target compiles its songs with the pinned mml2vgm.
    mml2vgm_pin.compiler(mml2vgm)
    if target == 'md':
        problems = sgdk_problems() + missing_tools()
        if problems:
            raise ValueError('; '.join(problems))
    # prepare validates the ROM before creating directories. The route is every way the route
    # definition has: the Mega Drive takes the ways of later plays too (a way a loop flag opens, as
    # the pink bookmark's cipher story; docs/branches.md), which only its runtime can gate, so the
    # Game Gear and the MSX take the first play's. There is no build of the first play alone for the
    # Mega Drive any more (2026-12-09): a build carries everything that is done. The MSX takes the main
    # scenario alone for now (2026-12-10, the user): the route and the detours that come back to it
    # (extract_route.main_scenario), and the ways to the endings in MSX_ENDINGS, not the ways to others.
    prepare(rom, source, ROOT / 'decoder', later_plays=target == 'md', main_only=target == 'msx',
            endings=MSX_ENDINGS if target == 'msx' else ())
    # Every target waits for the sounds' markers from the same measured frame counts, so the table is
    # checked against the sounds' own sequences before anything is built (rom_song.check_markers).
    rom_song.check_markers((source / 'original.smc').read_bytes(),
                           json.loads((ROOT / 'data/audio/early-solution-music.json')
                                      .read_text()).get('bgm_markers'))
    report = dict(status='running', target=target, source=source_state())
    if target == 'gg':
        return convert_gg(source, output, report, trace_cache, mml2vgm, jobs)
    if target == 'msx':
        return convert_msx(source, output, report, trace_cache, mml2vgm, jobs)
    try:
        # Every song of the route, traced on the ROM's driver and written as MML for mml2vgm
        # (converter/md/md_music.py): XGM2 files that rescomp compiles for the driver. Nothing is
        # fetched: the fan-made MIDI left the Mega Drive on 2026-11-28 (akiyan/kamaitachi-ops#88).
        # `trace_cache` keeps them, as it does for the Game Gear.
        songs = output / 'songs'
        md_songs(songs, (source / 'original.smc').read_bytes(), cache=trace_cache, mml2vgm=mml2vgm, jobs=jobs)
        route = source / 'route/route.json'
        assets = output / 'assets'
        profile = profile_data(source, assets / 'profile')
        staff_roll(source, assets / 'credits')
        backgrounds(route, source, assets, background_art,
                    [(b['name'], assets / 'profile' / b['file']) for b in profile['backgrounds']])
        if title:
            title_screen(source, assets / 'title')
            logo_screen(source, assets / 'logo')
        silhouettes(route, source, assets)
        record(source, ROOT / 'data/audio/early-solution-sfx.json')
        sound_effects(route, ROOT / 'data/audio/early-solution-music.json', source, assets)
        font = assets / 'font'
        font.mkdir()
        for name in ('kamaitachi_rom_font.bdf', 'kamaitachi_font_metadata.json'):
            shutil.copy2(source / 'out/gfx/font' / name, font / name)
        shutil.copy2(ROOT / 'data/routes/ui-glyphs.json', font / 'ui-glyphs.json')
        link(assets, songs)
        report['result'] = build_md(output / 'build', route, assets, jobs,
                                    title_art=title_art if title else None, title=title, mapper=md_mapper)
        report['status'] = 'passed'
    except BaseException as exc:
        report.update(status='failed', error=str(exc))
        raise
    finally:
        (output / 'conversion.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def convert_gg(source, output, report, trace_cache=None, mml2vgm=None, jobs=2):
    """The Game Gear ROM: the power-on logo, copyright and title, then the route's text, with
    the songs from the ROM's sequences on the PSG (docs/gg.md)."""
    try:
        left_out = []
        gg_route.prepare(source)
        ways = route_text.load_ways(source, ROOT, left_out)
        report['left_out_ways'] = left_ways(json.loads((source / 'route/route.json').read_text()), left_out)
        # The songs from the SFC ROM's own sequences, through mml2vgm (2026-11-27; the fan-made MIDI before),
        # and only those these ways can start (2026-12-11, as the MSX2's build does).
        left_out_songs = []
        music = gg_music.build_rom(output / 'assets/music', (source / 'original.smc').read_bytes(),
                                   cache=trace_cache, mml2vgm=mml2vgm, jobs=jobs,
                                   played=route_text.songs_played(way.tokens for way in ways),
                                   left_out=left_out_songs)
        report['left_out_songs'] = [dict(logical=logical, title=title) for logical, title in left_out_songs]
        sfx = gg_sfx.build(source, output / 'assets/sfx', ways[0].tokens, jobs=jobs,
                           others=[way.tokens for way in ways[1:]])
        credits = gg_credits.build(source, output / 'assets/credits')
        snow = gg_snow.build(output / 'assets/snow', gg_snow.snow_wind.table((source / 'original.smc').read_bytes()))
        boot = gg_boot.build(source, output / 'assets/boot')
        text = gg_text.build(source, output / 'assets/text', (source / 'original.smc').read_bytes(), music, sfx)
        profile = gg_profile.build(source, output / 'assets/profile', (source / 'original.smc').read_bytes(),
                                   text['codes'])
        scene = gg_scene.build(source, output / 'assets/scene', (source / 'original.smc').read_bytes(),
                               jobs=jobs, low=text['lowered'])
        streams = {'boot': ((output / 'assets/boot/boot.stream').read_bytes(), gg_rom.boot_defines(boot)),
                   'font': ((output / 'assets/text/font.bin').read_bytes(), {}),
                   'text': ((output / 'assets/text/text.bin').read_bytes(), {}),
                   'profile': ((output / 'assets/profile/profile.bin').read_bytes(), {}),
                   'scene': ((output / 'assets/scene/scene.bin').read_bytes(), {}),
                   'tiles': ((output / 'assets/scene/tiles.bin').read_bytes(), {}),
                   'stretch': ((output / 'assets/scene/stretch.bin').read_bytes(), {}),
                   'iris': ((output / 'assets/scene/iris.bin').read_bytes(), {}),
                   'wave': ((output / 'assets/scene/wave.bin').read_bytes(), {}),
                   'music': ((output / 'assets/music/music.bin').read_bytes(), {}),
                   'sfx': ((output / 'assets/sfx/sfx.bin').read_bytes(), {}),
                   'credits': ((output / 'assets/credits/credits.bin').read_bytes(), {}),
                   'snow': ((output / 'assets/snow/snow.bin').read_bytes(), {}),
                   'save': ((output / 'assets/text/save-pages.bin').read_bytes(), {}),
                   'save_codes': ((output / 'assets/text/save-codes.bin').read_bytes(), {})}
        defines = {**gg_rom.text_defines(text), **gg_profile.defines(profile, boot['last_frame']),
                   **gg_scene.defines(scene), **gg_music.defines(music, boot['title']['first'], boot['title']['black']),
                   **gg_sfx.defines(sfx), **gg_credits.defines(credits),
                   **gg_snow.defines(snow)}
        report['result'] = gg_rom.build(output / 'build', streams, defines=defines)
        report['status'] = 'passed'
    except BaseException as exc:
        report.update(status='failed', error=str(exc))
        raise
    finally:
        (output / 'conversion.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def left_ways(route, left_out):
    """The report's entries for the branches route.json left out (its `left_out_branches`: prepare's
    main_only, numbered in the route definition's branches) and those route_text.ways left out (numbered
    in route.json's), each also printed."""
    out = list(route.get('left_out_branches', []))
    for number, reason in left_out:
        branch = route['branches'][number]
        out.append(dict(branch=number, node=branch['choice']['node'], option=branch['option'], reason=reason))
    for entry in out:
        print(f"Left out: branch {entry['branch']} ({entry['node']}, option {entry['option']}): {entry['reason']}")
    return out


def convert_msx(source, output, report, trace_cache=None, mml2vgm=None, jobs=2):
    """The MSX2 ROM: the fixed route's text in the source's layout on SCREEN5 over its pictures
    with their fades, the mapped songs on MSX-MUSIC and the PSG, the effects on the PSG and the bookmarks
    in the FM-PAC's SRAM (docs/msx.md)."""
    try:
        route = json.loads((source / 'route/route.json').read_text())
        punctuation = route_text.punctuation_glyphs(ROOT)
        # the route and the ways that leave it (route.json's branches), each with the events of its tokens;
        # the ways this port cannot take yet are named in the report (route_text.ways)
        left_out = []
        ways = route_text.ways(route, punctuation, left_out)
        report['left_out_ways'] = left_ways(route, left_out)
        sources = [route_text.way_origins(route, way, punctuation) for way in ways]
        tokens, (events, origins) = ways[0].tokens, sources[0]
        glyphs = font_source.bdf(source / 'out/gfx/font/kamaitachi_rom_font.bdf')
        names = route_text.default_names((source / 'original.smc').read_bytes())
        rom = (source / 'original.smc').read_bytes()
        records, pictures, scene, figures = msx_scene.build(
            source, [way.tokens for way in ways], rom,
            [msx_figures.blinds(way.tokens, o, e, rom) for way, (e, o) in zip(ways, sources)])
        music = msx_music.build(output / 'assets/music', rom, cache=trace_cache, mml2vgm=mml2vgm,
                                jobs=jobs, played=route_text.songs_played(way.tokens for way in ways))
        commands = msx_music.commands(tokens, music)
        sfx = msx_sfx.build(source, output / 'assets/sfx', tokens, [way.tokens for way in ways[1:]])
        morphs = gg_text.morph_steps(ways)      # the $103F steps below 30: pictures loaded darker
        pages = msx_save.pages(tokens, origins, events, records, commands, figures['commands'][0],
                               figures['full'], morphs=morphs, snowy=figures['snowy'])
        unmeasured = set()                      # darkenings the timing table lacks (effect_delays)
        branches = [dict(way=way, music=msx_music.commands(way.tokens, music), sounds=msx_sfx.commands(way.tokens, sfx),
                         figures=steps, delays=msx_text.effect_delays(way.tokens, o, e, unmeasured),
                         fade_delays=gg_text.input_delays(way.tokens),
                         snow_starts=msx_text.snow_starts(way.tokens, o, e))
                    for way, steps, (e, o) in zip(ways[1:], figures['commands'][1:], sources[1:])]
        # the ways' own pages after the route's (a cursor that has a page already: in the way's context)
        keys, route_pages = {page[1] for page in pages}, pages
        page_ways = [0] * len(pages)
        for number, (branch, (e, o)) in enumerate(zip(branches, sources[1:]), 1):
            way = branch['way']
            own = msx_save.pages(way.tokens, o, e, records, branch['music'], branch['figures'], figures['full'],
                                 way.start, way.merge, extract_route.branch_context(route, route['branches'][way.branch]),
                                 keys, morphs, figures['snowy'])
            branch['pages'] = {page[0]: len(pages) + n for n, page in enumerate(own)}
            pages = pages + own
            page_ways += [number] * len(own)
        changes = msx_figures.pack(figures, ways, pages, scene['pictures'])
        msx_scene.write(output / 'assets/scene', pictures, changes, scene)
        streams, defines, text = msx_text.build(output / 'assets/text', tokens, glyphs, names, records,
                                                commands, route_pages, msx_sfx.commands(tokens, sfx), figures['commands'][0],
                                                msx_text.effect_delays(tokens, origins, events, unmeasured),
                                                gg_text.input_delays(tokens), msx_text.snow_starts(tokens, origins, events),
                                                branches, morphs, figures['snowy'])
        defines['MORPH_MAPS'] = '{' + ','.join('{' + ','.join(map(str, row)) + '}'
                                               for row in gg_text.morph_maps(rom, morphs) or [list(range(32))]) + '}'
        # $01: the source's old-photograph tones, not a grey (luma_tone; the Mega Drive's since 2026-12-10)
        defines['SEPIA_TONES'] = '{' + ','.join('{%d,%d,%d}' % t for t in luma_tone.levels(rom)) + '}'
        for key in sorted(unmeasured):
            print(f'Unmeasured: the darkening at {key} has no from_input in the timing table: it starts when reached')
        report['unmeasured_effects'] = sorted(unmeasured)
        if gg_scene.RED_NOISE in records:
            defines.update(msx_noise.defines(rom, records[gg_scene.RED_NOISE]))
        streams['pictures'] = pictures
        streams['figures'] = changes
        defines.update(figures['defines'])
        streams['snow'] = msx_snow.build(rom)
        defines.update(msx_snow.defines())
        streams['particles'] = msx_particles.build(source, rom)
        defines.update(msx_particles.defines())
        streams['blades'] = msx_blades.build(rom)
        streams['wave'] = msx_wave.build(rom)
        defines.update(msx_wave.defines())
        streams['shutter'] = msx_shutter.build()
        defines.update(msx_shutter.defines())
        defines.update(msx_blades.defines())
        streams['credits'], credits_defines, report['credits'] = msx_credits.build(source)
        defines.update(credits_defines)
        streams['pages'] = msx_save.table(pages, text['page_positions'])
        # for the checks: each page's key, its way (route_text.ways), its clear's token and the waits before it there
        (output / 'assets/text/save-pages.json').write_text(json.dumps(msx_save.listing(pages, page_ways, ways)) + '\n')
        defines.update(PAGE_COUNT=len(pages), PAGE_RECORD=msx_save.RECORD)
        streams['music'] = (output / 'assets/music/music.bin').read_bytes()
        defines.update(msx_music.defines(music))
        streams['sfx'] = (output / 'assets/sfx/sfx.bin').read_bytes()
        defines.update(msx_sfx.defines(sfx))
        streams['front'], report['front'] = msx_front.build(source, output / 'assets/front', music)
        defines['FRONT'] = 1
        press = report['front']['title']
        defines.update(FRONT_TITLE_READY=press['ready'], FRONT_TITLE_FADE=press['fade'],
                       FRONT_TITLE_FADE_BANK=press['fade_bank'], FRONT_TITLE_FADE_ADDRESS=0x8000 + press['fade_address'])
        streams['profile'], profile_defines, report['profile'] = msx_profile.build(source, glyphs, names)
        streams['culprit'], culprit_defines, report['culprit'] = msx_culprit.build(rom, glyphs, msx_picture.TEXT_PALETTE)
        defines.update(culprit_defines)
        check = profile_source.culprit(rom)
        report['culprit']['keys'] = {f'{list_index},{branch}': msx_culprit.culprit_keys(msx_culprit.Parts(rom, glyphs), check,
                                                                                    list_index, branch)
                                     for list_index, branch in sorted({t[1:] for way in ways for t in way.tokens
                                                                       if t[0] == 'culprit'})}
        if not all(report['culprit']['keys'].values()):
            raise ValueError('No name the hiragana table can type takes a culprit\'s entry to the route\'s branch')
        defines.update(profile_defines, PROFILE=1, MUSIC_PROFILE=music['screens']['profile'],
                       PROFILE_SCRIPT=msx_text.script_start(tokens, gg_text.input_delays(tokens)))
        report['sfx'] = dict(bytes=sfx['bytes'], sounds=len(sfx['sounds']),
                             skipped=[s['logical'] for s in sfx['sounds'] if s.get('pcm_skipped')])
        report['music'] = dict(bytes=music['bytes'], songs=len(music['songs']), mml2vgm=music['mml2vgm'])
        report['text'] = {k: v for k, v in text.items() if k not in ('codes', 'page_positions')}
        report['pages'] = len(pages)
        report['scene'] = scene
        defines['PALETTE'] = msx_picture.palette_bytes(msx_picture.TEXT_PALETTE)
        defines['FIVE_TO_THREE'] = msx_scene.five_to_three()
        report['result'] = msx_rom.build(output / 'build', streams, defines=defines)
        report['status'] = 'passed'
    except BaseException as exc:
        report.update(status='failed', error=str(exc))
        raise
    finally:
        (output / 'conversion.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('rom', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--target', choices=TARGETS, default='md')
    p.add_argument('--md-mapper', choices=MD_MAPPERS, default='sega',
                   help='md: cartridge mapper (default: sega; everdrive-ssf uses Extended-SSF SRAM)')
    p.add_argument('--trace-cache', type=Path, help="a cache directory kept between runs: the songs' "
                   'traces of the ROM\'s driver, which every target makes its music from '
                   '(default: inside OUTPUT)')
    p.add_argument('--mml2vgm', type=Path, help="mml2vgm's console compiler (mvcx64) for the songs "
                   '(default: $MML2VGM, else the pinned build in vendor/mml2vgm-bin from '
                   './setup-mml2vgm-linux.sh)')
    p.add_argument('--jobs', type=int, default=2)
    p.add_argument('--background-art', type=Path, help='Optional user-provided tuned background directory')
    p.add_argument('--title-art', type=Path, help='Optional user-created artwork replacing the converted title')
    p.add_argument('--no-title', action='store_true', help='Start at the menu without the converted title')
    a = p.parse_args()
    if a.jobs < 1: p.error('--jobs must be positive')
    if a.title_art and a.no_title: p.error('--title-art cannot be combined with --no-title')
    result = convert(a.rom.resolve(), a.output.resolve(), a.target, a.jobs,
                     a.background_art, a.title_art, not a.no_title,
                     a.trace_cache.resolve() if a.trace_cache else None,
                     a.mml2vgm.resolve() if a.mml2vgm else None, md_mapper=a.md_mapper)
    print(json.dumps(result['result'], indent=2))

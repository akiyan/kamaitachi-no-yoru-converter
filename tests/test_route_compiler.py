import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'targets/md/engine/scripts'))
import compile_port
import port_route
from port_route import extract, background_fade_arg, blind_arg, RED_DELAY


class RouteCompiler(unittest.TestCase):
    def test_a_route_with_no_shake_reads_as_no_shake(self):
        # build_route_backgrounds writes shake: null when no way of the route shakes the screen
        # (a build of the first play's ways alone). The compiler took that for a table and broke.
        events = [dict(node='fixture', event=dict(op='text', source_ready_cursor=dict(bank=6, address=0x8000, bit_buffer=1),
                                                  text='x', glyph_codes=[1]))]
        backgrounds = dict(resources=[dict(sfc_id=1, md_id=0)], shake=None, snow_winds=None)
        pages, *_ = extract(dict(names={}, events=events), backgrounds, compile_port.OPS,
                            compile_port.PUNCT, compile_port.key)
        self.assertEqual([0], [page['scene']['shake'] for page in pages])

    def test_a_one_shot_shake_runs_but_leaves_no_shake_on_the_page(self):
        # $103A $34 shakes the picture for its table's own length and ends there, so nothing cancels
        # it and the page after it is not shaking: a resume of that page must not start it again.
        events = []
        def add(op, address, **kwargs):
            cursor = dict(bank=6, address=address, bit_buffer=1)
            events.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))
        add('control', 0x8100, token=0x103A, arguments=[dict(value=0x34)])
        add('text', 0x8102, text='x', glyph_codes=[1])
        add('control', 0x8104, token=0x1025, arguments=[])
        add('text', 0x8106, text='y', glyph_codes=[2])
        shakes = {'52': dict(address='$03:8D12', repeats=False, steps=[[3, 1], [-1, -3]])}
        backgrounds = dict(resources=[dict(sfc_id=1, md_id=0)], shake=shakes, snow_winds=None)
        pages, _, program, *_ = extract(dict(names={}, events=events), backgrounds, compile_port.OPS,
                                        compile_port.PUNCT, compile_port.key)
        self.assertEqual([0, 0], [page['scene']['shake'] for page in pages])
        # The shake is still asked for, as the only kind the route runs.
        self.assertIn((compile_port.OPS['PORT_SHAKE'], 1),
                      list(zip(program[::2], program[1::2])))

    def test_snow_mode_persists_across_pages_and_clears_on_source_stop(self):
        events = []
        def add(op, address, **kwargs):
            cursor = dict(bank=6, address=address, bit_buffer=1)
            events.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))

        for address, effect in [(0x834C, 8), (0x8446, 0), (0xC080, 9),
                                (0xC2B8, 0), (0xC6DA, 9), (0xC87E, 36)]:
            add('control', address, token=0x103A, arguments=[dict(value=effect)])
            add('text', address + 1, text='x', glyph_codes=[1])
            add('control', address + 2, token=0x1025)
            add('text', address + 3, text='x', glyph_codes=[1])

        pages, deferred, program, _, *_ = extract(dict(names={}, events=events),
            dict(resources=[dict(sfc_id=1, md_id=0)]), compile_port.OPS,
            compile_port.PUNCT, compile_port.key)
        modes = [8, 0, 0x0609, 0, 0x2409]
        # $24 breaks no page of its own (it writes nothing), so the last effect leaves one page.
        self.assertEqual([p['scene']['snow'] for p in pages],
                         [mode for mode in modes for _ in range(2)] + [0x2409])
        start, stop = compile_port.OPS['SNOWSTART'], compile_port.OPS['SNOWSTOP']
        self.assertEqual([(op, arg) for op, arg in zip(program[::2], program[1::2]) if op in (start, stop)],
                         [(start, 8), (stop, 0), (start, 0x0609), (stop, 0), (start, 0x2409)])
        # $24 ($103A 36) only takes the mode down: the snow of the last page falls on.
        self.assertEqual([e['token'] for e in deferred], [])

    def test_the_storm_starts_the_snow_and_its_own_word_ends_it(self):
        # $38 ($0C:CC22 on the way to ending 19) runs the forest's snow on the black screen with
        # palettes of its own, and $39 ($0C:CC72) is the word that ends it.
        events = []
        def add(op, address, **kwargs):
            cursor = dict(bank=12, address=address, bit_buffer=1)
            events.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))

        for address, effect in [(0xCC22, 56), (0xCC72, 57)]:
            add('control', address, token=0x103A, arguments=[dict(value=effect)])
            add('text', address + 1, text='x', glyph_codes=[1])
            add('control', address + 2, token=0x1025)
            add('text', address + 3, text='x', glyph_codes=[1])

        pages, _, program, *_ = extract(dict(names={}, events=events),
            dict(resources=[dict(sfc_id=1, md_id=0)]), compile_port.OPS,
            compile_port.PUNCT, compile_port.key)
        self.assertEqual([56, 56, 0, 0], [p['scene']['snow'] for p in pages])
        start, stop = compile_port.OPS['SNOWSTART'], compile_port.OPS['SNOWSTOP']
        self.assertEqual([(start, 56), (stop, 0)],
                         [(op, arg) for op, arg in zip(program[::2], program[1::2]) if op in (start, stop)])

    def test_the_storm_s_word_with_no_snow_running_writes_nothing(self):
        # $39 is only the word that ends the storm: where none runs, it leaves the program alone.
        events = [dict(node='fixture', event=dict(op='control', token=0x103A,
                                                  source_ready_cursor=dict(bank=12, address=0xCC72, bit_buffer=1),
                                                  arguments=[dict(value=57)])),
                  dict(node='fixture', event=dict(op='text', source_ready_cursor=dict(bank=12, address=0xCC74, bit_buffer=1),
                                                  text='x', glyph_codes=[1]))]
        _, _, program, *_ = extract(dict(names={}, events=events),
            dict(resources=[dict(sfc_id=1, md_id=0)]), compile_port.OPS,
            compile_port.PUNCT, compile_port.key)
        self.assertNotIn(compile_port.OPS['SNOWSTOP'], program[::2])

    def test_effect_24_leaves_the_snow_falling_until_25_and_a_fade_out(self):
        events = []
        def add(op, address, **kwargs):
            cursor = dict(bank=6, address=address, bit_buffer=1)
            events.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))
        # The way to ending 13: $0D:8512 starts the snow, $0D:8518 takes the mode down, and the
        # fade-outs that follow leave the snow falling until $25 ($0C:F988) puts the mode back.
        add('control', 0x8100, token=0x103A, arguments=[dict(value=9)])
        add('control', 0x8101, token=0x103A, arguments=[dict(value=36)])
        add('text', 0x8102, text='x', glyph_codes=[1])
        add('control', 0x8103, token=0x1025)
        add('control', 0x8104, token=0x1028, arguments=[dict(value=2)])
        add('text', 0x8105, text='x', glyph_codes=[1])
        add('control', 0x8106, token=0x1025)
        add('control', 0x8108, token=0x103A, arguments=[dict(value=37)])
        add('control', 0x8109, token=0x1028, arguments=[dict(value=2)])
        add('text', 0x810A, text='x', glyph_codes=[1])
        pages, deferred, program, _, *_ = extract(dict(names={}, events=events),
            dict(resources=[dict(sfc_id=1, md_id=0)]), compile_port.OPS,
            compile_port.PUNCT, compile_port.key)
        self.assertEqual([p['scene']['snow'] for p in pages], [9, 9, 0])
        start, stop = compile_port.OPS['SNOWSTART'], compile_port.OPS['SNOWSTOP']
        self.assertEqual([(op, arg) for op, arg in zip(program[::2], program[1::2]) if op in (start, stop)],
                         [(start, 9), (stop, 0)])
        self.assertEqual([e['token'] for e in deferred], [])

    def test_the_fade_out_ends_the_snow_and_the_picture_after_it_keeps_it(self):
        events = []
        def add(op, address, **kwargs):
            cursor = dict(bank=6, address=address, bit_buffer=1)
            events.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))
        # The source's own order where the snow starts ($06:8346): fade-out, snow, picture. The
        # snow goes on over the picture and ends at the next fade-out ($06:8444).
        add('control', 0x8100, token=0x1028, arguments=[dict(value=2)])
        add('control', 0x8101, token=0x103A, arguments=[dict(value=9)])
        add('control', 0x8102, token=0x1027, arguments=[dict(value=2), dict(value=1)])
        add('text', 0x8103, text='x', glyph_codes=[1])
        add('control', 0x8104, token=0x1025)
        add('text', 0x8105, text='x', glyph_codes=[1])
        add('control', 0x8106, token=0x1025)
        add('control', 0x8108, token=0x1028, arguments=[dict(value=2)])
        add('text', 0x810A, text='x', glyph_codes=[1])
        pages, deferred, program, _, *_ = extract(dict(names={}, events=events),
            dict(resources=[dict(sfc_id=1, md_id=0)]), compile_port.OPS,
            compile_port.PUNCT, compile_port.key)
        self.assertEqual([p['scene']['snow'] for p in pages], [9, 9, 0])
        start, stop = compile_port.OPS['SNOWSTART'], compile_port.OPS['SNOWSTOP']
        self.assertEqual([(op, arg) for op, arg in zip(program[::2], program[1::2]) if op in (start, stop)],
                         [(start, 9), (stop, 0)])

    def test_engine_service_1_starts_the_staff_roll_beside_the_pictures(self):
        events = []
        def add(token, *values):
            cursor = dict(bank=10, address=0xB600 + len(events), bit_buffer=1)
            events.append(dict(node='fixture', event=dict(op='control', token=token, source_ready_cursor=cursor,
                                                          arguments=[dict(value=v) for v in values])))
        add(0x103B, 1)
        add(0x1000, 10)
        add(0x1027, 100, 2)
        add(0x103B, 7)
        pages, deferred, program, _, *_ = extract(dict(names={}, events=events),
            dict(resources=[dict(sfc_id=1, md_id=0), dict(sfc_id=2, md_id=1)]), compile_port.OPS,
            compile_port.PUNCT, compile_port.key)
        ops = {v: k for k, v in compile_port.OPS.items()}
        # Without audio the program starts with the fixed placeholder music.
        self.assertEqual([ops[op] for op in program[::2]],
                         ['BG', 'CUT', 'BGM', 'PORT_CREDITS', 'WAIT', 'BG', 'FADEIN', 'END'])
        self.assertEqual(program[9], 100)
        self.assertEqual([(e['token'], e['arguments'][0]['value']) for e in deferred], [(0x103B, 7)])

    def test_command_load_latency_precedes_the_background(self):
        events = []
        for address, bg in ((0xB62C, 2), (0xB634, 2)):
            cursor = dict(bank=10, address=address, bit_buffer=1, lorom=f'$0A:{address:04X}')
            events.append(dict(node='fixture', event=dict(op='control', token=0x1027, source_ready_cursor=cursor,
                                                          arguments=[dict(value=100), dict(value=bg)])))
        backgrounds = dict(resources=[dict(sfc_id=1, md_id=0), dict(sfc_id=2, md_id=1)],
                           command_load_frames={'$0A:B62C': 13})
        _, _, program, _, *_ = extract(dict(names={}, events=events), backgrounds, compile_port.OPS,
                                      compile_port.PUNCT, compile_port.key)
        pairs = list(zip(program[::2], program[1::2]))
        latency = compile_port.OPS['PORT_BG_LATENCY']
        self.assertEqual([arg for op, arg in pairs if op == latency], [13])
        index = pairs.index((latency, 13))
        self.assertEqual(pairs[index + 1], (compile_port.OPS['BG'], 1))

    def test_background_fades_preserve_selector_and_async_mode(self):
        for token in (0x1027, 0x1028, 0x1029, 0x102A):
            arg = background_fade_arg(token, 90, 27)
            self.assertTrue(arg & 0x4000)
            self.assertEqual(bool(arg & 0x8000), token in (0x1029, 0x102A))
            self.assertEqual(arg & 127, 91 if token == 0x1029 else 90)
            self.assertEqual((arg >> 7) & 31, 27)
    def test_a_fade_speed_past_the_table_takes_the_step_the_source_reads_there(self):
        # $1029 127 sends the source one word past its own step table (16,416 instead of the 32,768
        # of its fastest step, so two frames instead of one) and $1028 227 far past it (6,656, on
        # the way $0C:F00C B): the conversion carries those words (converter/md/fade_steps.py) and
        # the command names one by its place among them.
        past = {128: 0, 227: 1}
        arg = background_fade_arg(0x1029, 127, 31, past)
        self.assertEqual(arg & 127, 0)
        self.assertTrue(arg & port_route.FADE_PAST_TABLE and arg & 0x8000)
        self.assertEqual(background_fade_arg(0x1028, 227, 30, past) & 127, 1)
        self.assertEqual(background_fade_arg(0x1028, 99, 30, past) & port_route.FADE_PAST_TABLE, 0)
        # A speed the conversion has no word for stops the build instead of fading by a guess.
        with self.assertRaises(ValueError): background_fade_arg(0x1027, 200, 31, past)
        with self.assertRaises(ValueError): background_fade_arg(0x1029, 128, 31)

    def test_choice_intro_preserves_the_source_controls_and_clear(self):
        for trailing in (None, 0x100E, 0x1001, 0x1025):
            address = 0x8000
            def event(op, **kw):
                nonlocal address
                address += 1
                return dict(node='test', event=dict(op=op, source_ready_cursor=dict(
                    bank=1, address=address, bit_buffer=1), **kw))
            events = [event('text', text='intro', glyph_codes=[1])]
            if trailing is not None:
                events.append(event('control', token=trailing, arguments=[dict(value=17)]))
            events.append(event('choice', selected_option=0, options=[dict(option_index=0,
                preview=[dict(op='text', glyph_codes=[2])])]))
            route = dict(names=dict(protagonist='透', heroine='真理'), events=events)
            pages, _, program, pcs, *_ = extract(route, dict(resources=[dict(sfc_id=1, md_id=0)]),
                compile_port.OPS, compile_port.PUNCT, compile_port.key)
            preceding = ({0x1001: 'WAIT', 0x1025: 'CLEAR'}).get(trailing, 'TEXT')
            self.assertEqual(program[pcs[-1] - 2], compile_port.OPS[preceding])
            if trailing == 0x1001:
                self.assertEqual(program[pcs[-1] - 1], 17)
            self.assertEqual(pages[-1]['choice_intro_runs'], [] if trailing == 0x1025 else [[1]] + (['\x01'] if trailing == 0x100E else []))

    def test_strict_stops_at_a_command_without_code(self):
        # A command the compiler has no code for is listed; with strict it stops the build unless
        # LEFT_OUT says why it is left out ($1015 is, $1099 is not; $103A by its first argument).
        import port_route
        def route(token, *args):
            cursor = dict(bank=1, address=0x8000, bit_buffer=1)
            return dict(names=dict(protagonist='透', heroine='真理'), events=[dict(node='test', event=dict(
                op='control', token=token, name='X', source_ready_cursor=cursor, arguments=[dict(value=v) for v in args]))])
        def compile_(r, strict):
            return extract(r, dict(resources=[dict(sfc_id=1, md_id=0)]), compile_port.OPS, compile_port.PUNCT,
                           compile_port.key, strict=strict)
        self.assertEqual(len(compile_(route(0x1099), False)[1]), 1)
        self.assertEqual(len(compile_(route(0x1015), True)[1]), 1)
        with self.assertRaisesRegex(ValueError, r'\$1099'): compile_(route(0x1099), True)
        self.assertEqual(port_route.not_left_out(compile_(route(0x103A, 0), False)[1]), [])
        with self.assertRaisesRegex(ValueError, r'\$103A'): compile_(route(0x103A, 99), True)

    def test_effect_order_hidden_text_continuation_and_endpoint(self):
        events = []
        def add(op, **kwargs):
            events.append(dict(node='fixture', event=dict(op=op,
                source_ready_cursor=dict(bank=1, address=0x8000+len(events), bit_buffer=1), **kwargs)))
        add('text', text='a', glyph_codes=[41])
        add('control', token=0x1028, arguments=[dict(value=100)])
        add('control', token=0x1027, arguments=[dict(value=100), dict(value=2)])
        add('text', text='b', glyph_codes=[42])
        add('control', token=0x1025)
        add('control', token=0x1024)
        add('text', text='hidden', glyph_codes=[99])
        add('control', token=0x1025)
        add('text', text='c', glyph_codes=[43])
        route = dict(names=dict(protagonist='透', heroine='真理'), events=events)
        backgrounds = dict(resources=[dict(sfc_id=1, md_id=0), dict(sfc_id=2, md_id=1)])
        pages, deferred, program, pcs, *_ = extract(route, backgrounds, compile_port.OPS, compile_port.PUNCT, compile_port.key)
        # The clear waits for input after text that had no wait ($00:AC7F).
        self.assertEqual([p['runs'] for p in pages], [[[41]], [[42], '\x10'], [[43]]])
        self.assertEqual([p['scene']['bg'] for p in pages], [0, 1, 1])
        self.assertEqual([program[pc] for pc in pcs], [8, 19, 8])
        self.assertEqual(program[-2:], [23, 0])
        self.assertEqual(deferred, [])

    def test_silhouette_preload_animation_clear_and_resume_scene(self):
        events = []
        def cmd(t, *args):
            events.append(dict(node='test', event=dict(op='control', token=t,
                arguments=[dict(value=v) for v in args],
                source_ready_cursor=dict(bank=1,address=0x8000+len(events),bit_buffer=1))))
        def text():
            events.append(dict(node='test', event=dict(op='text',text='x',glyph_codes=[1],
                source_ready_cursor=dict(bank=1,address=0x8000+len(events),bit_buffer=1))))
        cmd(0x1028, 122); cmd(0x1032, 1); cmd(0x1027, 122, 1); text()
        cmd(0x1025); cmd(0x102E, 80, 1); text()
        cmd(0x1025); cmd(0x102B, 80, 2); text()
        cmd(0x1025); cmd(0x1027, 122, 1); text()
        sil = dict(resources=[dict(sfc_id=257,steps=[dict(md_id=4,duration=2),dict(md_id=5,duration=3)]),
                              dict(sfc_id=2,steps=[dict(md_id=6,duration=2)])])
        result = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0)]),
                         compile_port.OPS,compile_port.PUNCT,compile_port.key,sil)
        pages,deferred,program,pcs,*_=result
        self.assertEqual([p['scene']['silhouettes'] for p in pages], [[5],[],[6],[]])
        pairs=list(zip(program[::2],program[1::2]))
        sil_wait=compile_port.OPS['PORT_SIL_WAIT']
        self.assertEqual(pairs[4:11],[(0,0),(10,4),(1,background_fade_arg(0x1027,122,31)),(10,4),(sil_wait,2),(10,5),(sil_wait,3)])
        self.assertIn((11,5),pairs)
        self.assertEqual(deferred,[])

    def test_audio_stop_targets_current_sound_and_resume_state(self):
        events=[]
        for index,(token,args) in enumerate([(0x1041,[42]),(0x1042,[0]),(0x1044,[10,42]),(0x1043,[30,0])]):
            cursor=dict(bank=1,address=0x8000+index*2,bit_buffer=1)
            events.append(dict(node='test',event=dict(op='control',token=token,arguments=[dict(value=a) for a in args],source_ready_cursor=cursor)))
            events.append(dict(node='test',event=dict(op='text',text='x',glyph_codes=[1],source_ready_cursor={**cursor,'address':cursor['address']+1})))
        pages, deferred, program, pcs, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0)]),
            compile_port.OPS,compile_port.PUNCT,compile_port.key,audio=dict(bgm={'42':3,'0':7},tempo={'42':128,'0':130}))
        self.assertEqual([p['scene']['bgm'] for p in pages],[3,3,65535,7])
        self.assertEqual(deferred,[])
        pairs=list(zip(program[::2],program[1::2]))
        self.assertNotIn((5,60),pairs)
        self.assertIn((25,240),pairs);self.assertIn((24,79),pairs)

    def test_play_with_a_control_starts_the_song_at_its_selector(self):
        events=[]
        for i,(token,args) in enumerate([(0x1048,[1,7]),(0x1048,[2,7])]):
            events.append(dict(node='fixture',event=dict(op='control',token=token,
                arguments=[dict(value=a) for a in args],source_ready_cursor=dict(bank=1,address=0x8000+i,bit_buffer=1))))
        events.append(dict(node='fixture',event=dict(op='text',glyph_codes=[1],text='x',
            source_ready_cursor=dict(bank=1,address=0x8010,bit_buffer=1))))
        events.append(dict(node='fixture',event=dict(op='control',token=0x1044,arguments=[dict(value=5),dict(value=7)],
            source_ready_cursor=dict(bank=1,address=0x8011,bit_buffer=1))))
        audio=dict(bgm={'7':17},tempo={'7':100},volume_controls={},selections=[dict(logical=7,control=1,song=117)])
        pages, deferred, program, _, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0)]),
            compile_port.OPS,compile_port.PUNCT,compile_port.key,audio=audio)
        pairs=list(zip(program[::2],program[1::2]))
        self.assertEqual([arg for op,arg in pairs if op==compile_port.OPS['BGM']],[117])
        self.assertEqual(pages[0]['scene']['bgm'],117)
        self.assertEqual([d['token'] for d in deferred],[0x1048])      # a selector that no table maps
        self.assertEqual(sum(op==compile_port.OPS['BGMFADEOUT_FRAMES'] for op,_ in pairs),1)

    def test_ending_count_comes_before_the_staff_roll(self):
        events=[]
        for i,args in enumerate([[36],[7],[1]]):
            events.append(dict(node='fixture',event=dict(op='control',token=0x103B,
                arguments=[dict(value=a) for a in args],source_ready_cursor=dict(bank=1,address=0x8000+i,bit_buffer=1))))
        _, _, program, _, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0)]),
            compile_port.OPS,compile_port.PUNCT,compile_port.key)
        names={v:k for k,v in compile_port.OPS.items()}
        ops=[names[op] for op in program[::2]]
        self.assertLess(ops.index('PORT_COUNT_ENDING'),ops.index('PORT_CREDITS'))

    def test_song_in_parts_plays_its_intro_then_switches(self):
        events=[]
        for i,(token,args) in enumerate([(0x1041,[27]),(0x1047,[2,27]),(0x1047,[1,27])]):
            events.append(dict(node='fixture',event=dict(op='control',token=token,
                arguments=[dict(value=a) for a in args],source_ready_cursor=dict(bank=1,address=0x8000+2*i,bit_buffer=1))))
            events.append(dict(node='fixture',event=dict(op='text',glyph_codes=[1],text='x',
                source_ready_cursor=dict(bank=1,address=0x8001+2*i,bit_buffer=1))))
        section=dict(logical=27,control=1,first_seconds=35.8125,period_seconds=36.75,intro=dict(song=142),theme=dict(song=143))
        audio=dict(bgm={'27':42},tempo={'27':80},volume_controls={},sections=[section])
        pages, deferred, program, _, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0)]),
            compile_port.OPS,compile_port.PUNCT,compile_port.key,audio=audio)
        pairs=list(zip(program[::2],program[1::2]))
        self.assertEqual([arg for op,arg in pairs if op==compile_port.OPS['BGM']],[142])
        self.assertEqual([arg for op,arg in pairs if op==compile_port.OPS['PORT_BGM_SECTION']],[0])
        # A resume after the control plays the next part.
        self.assertEqual([p['scene']['bgm'] for p in pages],[142,143])
        self.assertEqual([d['token'] for d in deferred],[0x1047])      # another control is not the section's

    def test_song_marker_waits_for_the_song_time(self):
        events=[]
        for i,(token,args) in enumerate([(0x1041,[21]),(0x1046,[21]),(0x1046,[21]),(0x1046,[21])]):
            events.append(dict(node='fixture',event=dict(op='control',token=token,
                arguments=[dict(value=a) for a in args],source_ready_cursor=dict(bank=1,address=0x8000+i,bit_buffer=1))))
        audio=dict(bgm={'21':28},tempo={'21':80},bgm_markers={'21':[600,1200]})
        _, deferred, program, _, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0)]),
            compile_port.OPS,compile_port.PUNCT,compile_port.key,audio=audio)
        pairs=list(zip(program[::2],program[1::2]))
        # The n-th read waits for the n-th marker; one past the table waits for nothing.
        self.assertEqual([arg for op,arg in pairs if op==compile_port.OPS['PORT_BGM_WAIT']],[600,1200])
        self.assertEqual([d['token'] for d in deferred],[0x1046])

    def test_a_silent_sound_waits_for_its_end_after_every_start(self):
        """$1046 clears the marker counter, so a sound with no marker of its own waits for its end.

        Sound 22 is silent on the source and the build never plays it; the way starts it and waits for
        it, and each read after a start takes the sound's own length again (ending 8, 2026-12-02).
        """
        events=[]
        for i,(token,args) in enumerate([(0x1041,[22]),(0x1046,[22]),(0x1041,[22]),(0x1046,[22])]):
            events.append(dict(node='fixture',event=dict(op='control',token=token,
                arguments=[dict(value=a) for a in args],source_ready_cursor=dict(bank=1,address=0x8000+i,bit_buffer=1))))
        audio=dict(bgm={},tempo={},bgm_markers={'22':[14]})
        _, deferred, program, _, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0)]),
            compile_port.OPS,compile_port.PUNCT,compile_port.key,audio=audio)
        pairs=list(zip(program[::2],program[1::2]))
        self.assertEqual([arg for op,arg in pairs if op==compile_port.OPS['WAIT']],[14,14])
        self.assertEqual([d['token'] for d in deferred],[0x1041,0x1041])   # the silent starts are left out

    def test_a_fading_song_is_waited_for_by_its_fade(self):
        """$1046 on the song a $1044 is fading out waits for that fade, not for a measured time.

        The source's wait ends when the sound stops, and a looping song with no $E1 in its sequence
        is stopped by the fade itself (sound 8 at ending 9, $0A:836E). The engine knows how far its
        own fade has come, so the way needs no frame count for it.
        """
        events=[]
        for i,(token,args) in enumerate([(0x1041,[8]),(0x1044,[20,8]),(0x1046,[8]),(0x1046,[8]),
                                         (0x1041,[8]),(0x1046,[8])]):
            events.append(dict(node='fixture',event=dict(op='control',token=token,
                arguments=[dict(value=a) for a in args],source_ready_cursor=dict(bank=1,address=0x8000+i,bit_buffer=1))))
        audio=dict(bgm={'8':11},tempo={'8':110},bgm_markers={},markerless_songs=[8])
        _, deferred, program, _, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0)]),
            compile_port.OPS,compile_port.PUNCT,compile_port.key,audio=audio)
        pairs=list(zip(program[::2],program[1::2]))
        self.assertEqual([arg for op,arg in pairs if op==compile_port.OPS['BGMFADEOUT_FRAMES']],[140])
        # Both reads after the fade wait for it; the song started again is not fading, so its read
        # has nothing to wait for and the build stops on it instead of inventing a wait.
        self.assertEqual([op for op,_ in pairs].count(compile_port.OPS['PORT_BGM_FADE_WAIT']),2)
        self.assertEqual([d['token'] for d in deferred],[0x1046])

    def test_the_whole_plane_dissolve_takes_the_end_glyph(self):
        """Picture effects $50 and $51 are one op; the argument says whether the glyph goes too.

        The source runs the same routine over $2C00 bytes of its text buffer for $50 and $3800 for
        $51: 704 of its 16-byte tiles against all 896 of the plane, so $51 also takes rows 22-25,
        where the 「終」 glyph is ($03:85FD, $03:8602). The Mega Drive draws that glyph as a sprite,
        so the argument carries the difference.
        """
        events=[]
        for i,effect in enumerate([80, 81]):
            events.append(dict(node='fixture',event=dict(op='control',token=0x103A,
                arguments=[dict(value=effect)],source_ready_cursor=dict(bank=1,address=0x8000+i,bit_buffer=1))))
        _, _, program, _, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0)]),
            compile_port.OPS,compile_port.PUNCT,compile_port.key)
        pairs=list(zip(program[::2],program[1::2]))
        self.assertEqual([arg for op,arg in pairs if op==compile_port.OPS['PORT_TEXT_DISSOLVE']],[0,1])

    def test_a_fading_song_with_a_marker_keeps_its_own_handling(self):
        """The same fade on a song whose sequence does have a marker is not the fade wait.

        The source's wait ends at the marker or at the fade, whichever comes first, and 45 and 68 on
        the route are left out with a reason (LEFT_OUT); only a markerless song waits for the fade.
        """
        events=[]
        for i,(token,args) in enumerate([(0x1041,[45]),(0x1044,[100,45]),(0x1046,[45])]):
            events.append(dict(node='fixture',event=dict(op='control',token=token,
                arguments=[dict(value=a) for a in args],source_ready_cursor=dict(bank=1,address=0x8000+i,bit_buffer=1))))
        audio=dict(bgm={'45':45},tempo={'45':108},bgm_markers={},markerless_songs=[8])
        _, deferred, program, _, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0)]),
            compile_port.OPS,compile_port.PUNCT,compile_port.key,audio=audio)
        self.assertNotIn(compile_port.OPS['PORT_BGM_FADE_WAIT'],program[::2])
        self.assertEqual([d['token'] for d in deferred],[0x1046])

    def test_a_second_read_without_a_start_has_no_marker(self):
        events=[]
        for i,(token,args) in enumerate([(0x1041,[22]),(0x1046,[22]),(0x1046,[22])]):
            events.append(dict(node='fixture',event=dict(op='control',token=token,
                arguments=[dict(value=a) for a in args],source_ready_cursor=dict(bank=1,address=0x8000+i,bit_buffer=1))))
        audio=dict(bgm={},tempo={},bgm_markers={'22':[14]})
        with self.assertRaisesRegex(ValueError,'no marker 1'):
            extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0)]),
                compile_port.OPS,compile_port.PUNCT,compile_port.key,audio=audio)

    def test_bgm_scalar_control_is_emitted_and_saved(self):
        events=[]
        for i,(token,args) in enumerate([(0x1041,[1]),(0x1047,[33,8]),(0x1047,[33,1])]):
            events.append(dict(node='fixture',event=dict(op='control',token=token,
                arguments=[dict(value=a) for a in args],source_ready_cursor=dict(bank=1,address=0x8000+i,bit_buffer=1))))
        events.append(dict(node='fixture',event=dict(op='text',glyph_codes=[1],text='x',
            source_ready_cursor=dict(bank=1,address=0x8010,bit_buffer=1))))
        audio=dict(bgm={'1':4,'8':11},tempo={'1':80,'8':110},
            volume_controls={'33':dict(kind='ramp',rate=-20,target=56)})
        pages, deferred, program, _, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0)]),
            compile_port.OPS,compile_port.PUNCT,compile_port.key,audio=audio)
        pairs=list(zip(program[::2],program[1::2]))
        self.assertEqual(pairs.count((compile_port.OPS['PORT_BGM_TARGET'],56)),1)
        self.assertIn((compile_port.OPS['PORT_BGM_RAMP'],192),pairs)
        self.assertEqual(pages[0]['scene']['bgm_level'],56)
        self.assertEqual(deferred,[])

    def test_selector_replaces_loop_with_finite_release(self):
        events=[]
        controls = [(0x1041,[147]), (0x1047,[2,147]), (0x1047,[1,147]),
                    (0x1047,[8,147]), (0x1046,[147]), (0x1042,[147])]
        for i,(token,args) in enumerate(controls):
            cursor=dict(bank=1,address=0x9000+i*2,bit_buffer=1)
            events.append(dict(node='test',event=dict(op='control',token=token,arguments=[dict(value=a) for a in args],source_ready_cursor=cursor)))
            events.append(dict(node='test',event=dict(op='text',text='x',glyph_codes=[1],source_ready_cursor={**cursor,'address':cursor['address']+1})))
        audio=dict(bgm={},sfx=[dict(logical_id=147,md_id=0,loop=True,controls={'1':1,'2':0,'8':2}),
            dict(logical_id=1000,md_id=1,loop=True),
            dict(logical_id=1001,md_id=2,loop=False,marker_min_frames=61,marker_frames=[])])
        pages, deferred, program, _, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0)]),compile_port.OPS,compile_port.PUNCT,compile_port.key,audio=audio)
        self.assertEqual([p['scene']['ambience'] for p in pages],[0,0,1,65535,65535,65535])
        pairs=list(zip(program[::2],program[1::2]))
        self.assertEqual([arg for op,arg in pairs if op == compile_port.OPS['PORT_SFX_PLAY']], [0,1,2])
        self.assertIn((compile_port.OPS['PORT_SFX_WAIT'],2),pairs)
        self.assertIn((compile_port.OPS['PORT_SFX_STOP'],2),pairs)
        self.assertEqual(deferred,[])

    def test_marker_of_a_faded_ambience_waits_for_the_fade(self):
        """$1046 on a sound with no marker of its own ends when the sound stops, and a $1044 before
        it is what stops it: the wait is that fade's frames (sound 32 at $0D:C08A, 63 at $0B:B5DC).
        A sound that is cut by $1042 instead has nothing left to wait for, and one whose own end
        comes first frees the slot there."""
        events=[]
        controls=[(0x1041,[32]),(0x1044,[30,32]),(0x1046,[32]),
                  (0x1041,[63]),(0x1042,[63]),(0x1046,[63]),
                  (0x1041,[70]),(0x1044,[30,70]),(0x1046,[70])]
        for i,(token,args) in enumerate(controls):
            cursor=dict(bank=1,address=0x9000+i*2,bit_buffer=1)
            events.append(dict(node='test',event=dict(op='control',token=token,
                arguments=[dict(value=a) for a in args],source_ready_cursor=cursor)))
            events.append(dict(node='test',event=dict(op='text',text='x',glyph_codes=[1],
                source_ready_cursor={**cursor,'address':cursor['address']+1})))
        audio=dict(bgm={},sfx=[
            dict(logical_id=32,md_id=0,loop=True,markerless=True,tempo=110,marker_min_frames=0,marker_frames=[]),
            dict(logical_id=63,md_id=1,loop=True,markerless=True,tempo=60,marker_min_frames=0,marker_frames=[]),
            # Its own end (12 frames) comes before the fade (93), so the slot frees there.
            dict(logical_id=70,md_id=2,loop=False,markerless=True,tempo=110,marker_min_frames=12,marker_frames=[])])
        pages, deferred, program, _, *_ = extract(dict(names={},events=events),
            dict(resources=[dict(sfc_id=1,md_id=0)]),compile_port.OPS,compile_port.PUNCT,
            compile_port.key,audio=audio)
        pairs=list(zip(program[::2],program[1::2]))
        waits=[arg for op,arg in pairs if op == compile_port.OPS['WAIT']]
        # 4096/30 steps at 0.8 x tempo a second: 93 frames at tempo 110, and the 70's own 12.
        self.assertEqual([wait for wait in waits if wait in (93,12)],[93,12])
        # The $1042 cut sound 63, so its read has nothing to wait for and no code: it is deferred.
        self.assertEqual([d['token'] for d in deferred],[0x1046])
        self.assertEqual([d['arguments'][0]['value'] for d in deferred],[63])

    def test_selector_that_ends_a_loop_stops_it(self):
        events=[]
        for i,(token,args) in enumerate([(0x1041,[139]),(0x1047,[9,139]),(0x1041,[22])]):
            cursor=dict(bank=1,address=0x9000+i*2,bit_buffer=1)
            events.append(dict(node='test',event=dict(op='control',token=token,arguments=[dict(value=a) for a in args],source_ready_cursor=cursor)))
            events.append(dict(node='test',event=dict(op='text',text='x',glyph_codes=[1],source_ready_cursor={**cursor,'address':cursor['address']+1})))
        audio=dict(bgm={},sfx=[dict(logical_id=139,md_id=0,loop=True,controls={'9':None})])
        pages, deferred, program, _, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0)]),compile_port.OPS,compile_port.PUNCT,compile_port.key,audio=audio)
        self.assertEqual([p['scene']['ambience'] for p in pages],[0,65535])     # the unmapped sound starts no page
        self.assertIn((compile_port.OPS['PORT_SFX_STOP'],0),list(zip(program[::2],program[1::2])))
        self.assertEqual([(d['token'],d['arguments'][0]['value']) for d in deferred],[(0x1041,22)])

    def test_ambience_replacement_and_targeted_stop(self):
        events=[]
        controls=[(0x1041,[80]),(0x1041,[81]),(0x1042,[80]),(0x1041,[82]),(0x1044,[30,81])]
        for i,(token,args) in enumerate(controls):
            cursor=dict(bank=1,address=0x9000+i*2,bit_buffer=1)
            events.append(dict(node='test',event=dict(op='control',token=token,arguments=[dict(value=a) for a in args],source_ready_cursor=cursor)))
            events.append(dict(node='test',event=dict(op='text',text='x',glyph_codes=[1],source_ready_cursor={**cursor,'address':cursor['address']+1})))
        audio=dict(bgm={},sfx=[dict(logical_id=80,md_id=0,loop=True),dict(logical_id=81,md_id=1,loop=True),dict(logical_id=82,md_id=2,loop=False)])
        pages, deferred, program, pcs, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0)]),
             compile_port.OPS,compile_port.PUNCT,compile_port.key,audio=audio)
        self.assertEqual([p['scene']['ambience'] for p in pages],[0,1,1,1,65535])
        self.assertEqual(deferred,[])
        self.assertEqual(sum(o==26 for o in program[::2]),3)

    def test_source_fade_rate_and_yield_duration(self):
        from port_route import music_fade_frames
        self.assertEqual(music_fade_frames(10,128),240)
        self.assertEqual(music_fade_frames(127,60),10)
        with self.assertRaises(ValueError):music_fade_frames(0,60)
        def e(t,values):return dict(node='test',event=dict(op='control',token=t,arguments=[dict(value=v) for v in values],source_ready_cursor=dict(bank=1,address=0x8000,bit_buffer=1)))
        events=[e(0x1000,[3]),e(0x101A,[169]),e(0x103A,[17]),e(0x103A,[1])]
        events.append(dict(node='test',event=dict(op='text',text='x',glyph_codes=[1],source_ready_cursor=dict(bank=1,address=0x8001,bit_buffer=1))))
        pages, deferred, program, _, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0)]),compile_port.OPS,compile_port.PUNCT,compile_port.key)
        self.assertEqual(pages[0]['scene']['text_y'],168)
        self.assertEqual(pages[0]['scene']['palette_mode'],1)
        self.assertIn((7,30),list(zip(program[::2],program[1::2])))
        self.assertEqual(deferred,[])

    def test_tones_stop_on_a_picture_past_the_table(self):
        # $103A 1 on a picture with a colour past the tone table's last entry (the source's black there)
        def e(t,values):return dict(node='test',event=dict(op='control',token=t,arguments=[dict(value=v) for v in values],source_ready_cursor=dict(bank=1,address=0x8000,bit_buffer=1)))
        events=[e(0x103A,[1]),dict(node='test',event=dict(op='text',text='x',glyph_codes=[1],source_ready_cursor=dict(bank=1,address=0x8001,bit_buffer=1)))]
        with self.assertRaisesRegex(ValueError,'tone table'):
            extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0,source_luma_black=True)]),compile_port.OPS,compile_port.PUNCT,compile_port.key)

    def test_the_white_wash_has_code_of_its_own(self):
        # Picture effect $16: the picture washes out to near white and comes back (PORT_WHITEOUT), so
        # it is not one of the commands the compiler leaves out.
        cursor=dict(bank=1,address=0x8000,bit_buffer=1)
        events=[dict(node='test',event=dict(op='control',token=0x103A,
            arguments=[dict(value=22)],source_ready_cursor=cursor))]
        _, deferred, program, _, *_ = extract(dict(names={},events=events),
            dict(resources=[dict(sfc_id=1,md_id=0)]),compile_port.OPS,compile_port.PUNCT,compile_port.key,strict=True)
        self.assertIn(compile_port.OPS['PORT_WHITEOUT'],program[::2])
        self.assertEqual(deferred,[])

    def test_the_red_wipe_has_code_and_leaves_the_screen_black(self):
        # Picture effect $3A: red bands sweep out and go out black (PORT_RED_WIPE), so a fade-out
        # after it has nothing left to take down.
        cursor=dict(bank=1,address=0x8000,bit_buffer=1)
        events=[dict(node='test',event=dict(op='control',token=0x103A,
            arguments=[dict(value=58)],source_ready_cursor=cursor))]
        events.append(dict(node='test',event=dict(op='control',token=0x1028,
            arguments=[dict(value=127)],source_ready_cursor=cursor)))
        _, deferred, program, _, *_ = extract(dict(names={},events=events),
            dict(resources=[dict(sfc_id=1,md_id=0)]),compile_port.OPS,compile_port.PUNCT,compile_port.key,strict=True)
        ops=program[::2]
        self.assertLess(ops.index(compile_port.OPS['PORT_RED_WIPE']),ops.index(compile_port.OPS['FADEOUT']))
        self.assertEqual(deferred,[])

    def test_red_screen_comes_before_its_fade_out(self):
        cursor=dict(bank=1,address=0x8000,bit_buffer=1)
        events=[dict(node='test',event=dict(op='control',token=0x103A,
            arguments=[dict(value=v)],source_ready_cursor=cursor)) for v in (14,69)]
        _, deferred, program, _, *_ = extract(dict(names={},events=events),
            dict(resources=[dict(sfc_id=1,md_id=0)]),
            compile_port.OPS,compile_port.PUNCT,compile_port.key)
        ops=program[::2]
        red=ops.index(compile_port.OPS['PORT_RED'])
        self.assertEqual(program[2*red+1],RED_DELAY)
        self.assertLess(red,ops.index(compile_port.OPS['FADEOUT']))
        self.assertEqual(deferred,[])

    def test_vertical_stretch_keeps_effect_before_following_fade(self):
        cursor=dict(bank=1,address=0x8000,bit_buffer=1)
        events=[dict(node='test',event=dict(op='control',token=t,
            arguments=[dict(value=v)],source_ready_cursor=cursor))
            for t,v in [(0x103A,6),(0x1028,127)]]
        _, deferred, program, _, *_ = extract(dict(names={},events=events),
            dict(resources=[dict(sfc_id=1,md_id=0)]),
            compile_port.OPS,compile_port.PUNCT,compile_port.key)
        ops=program[::2]
        self.assertLess(ops.index(compile_port.OPS['PORT_STRETCH']),ops.index(compile_port.OPS['FADEOUT']))
        self.assertEqual(deferred,[])

    def test_name_entry_shows_with_its_check_list_and_the_route_branch(self):
        events = []
        def add(op, **kwargs):
            cursor = dict(bank=14, address=0xE6CA + len(events), bit_buffer=1)
            events.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))
        add('control', token=0x103B, arguments=[dict(value=4)])
        add('control', token=0x103B, arguments=[dict(value=0x21)])
        add('control', token=0x1027, arguments=[dict(value=100), dict(value=1)])
        add('choice', token=0x1053, selected_option=1, options=[dict(option_index=i, preview=[]) for i in range(5)])
        pages, deferred, program, _, *_ = extract(dict(names={}, events=events),
            dict(resources=[dict(sfc_id=1, md_id=0)]), compile_port.OPS, compile_port.PUNCT, compile_port.key)
        ops = {v: k for k, v in compile_port.OPS.items()}
        pairs = [(ops[op], arg) for op, arg in zip(program[::2], program[1::2])]
        # List 1, and a bit for every branch the build has: only the way's option 1 here.
        self.assertIn(('PORT_CULPRIT', 1 << 8 | 1 << 1), pairs)
        self.assertLess(pairs.index(('PORT_CULPRIT', 0x102)), [name for name, _ in pairs].index('FADEIN'))
        # A name entry without its check and branch is not compiled.
        with self.assertRaises(ValueError):
            extract(dict(names={}, events=events[:1]), dict(resources=[dict(sfc_id=1, md_id=0)]),
                    compile_port.OPS, compile_port.PUNCT, compile_port.key)

    def test_name_entry_accepts_every_branch_the_build_has_and_echoes_the_checked_name(self):
        # A branch rooted at the check's choice (the way to ending 8): the entry takes a name that
        # leads to either option, and the text of each way prints the name that check left ($101F).
        events, own = [], []
        def add(where, op, **kwargs):
            cursor = dict(bank=14, address=0xF680 + len(events) + len(own), bit_buffer=1)
            where.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))
        add(events, 'control', token=0x103B, arguments=[dict(value=4)])
        add(events, 'control', token=0x103B, arguments=[dict(value=0x22)])
        add(events, 'control', token=0x1027, arguments=[dict(value=100), dict(value=1)])
        add(events, 'choice', token=0x1053, selected_option=0,
            options=[dict(option_index=i, preview=[]) for i in range(5)])
        add(events, 'control', token=0x101F)
        add(events, 'text', text='x', glyph_codes=[1])
        add(events, 'control', token=0x1025)
        add(own, 'control', token=0x101F)
        add(own, 'text', text='y', glyph_codes=[2])
        add(own, 'control', token=0x1025)
        route = dict(names={}, events=events, branches=[dict(
            choice=dict(node='fixture', cursor=[14, 0xF683, 1], index=3), option=1, events=own,
            merge=None, parent=None)])
        pages, _, program, _, _, checks, _gates = extract(route, dict(resources=[dict(sfc_id=1, md_id=0)]),
                                                  compile_port.OPS, compile_port.PUNCT, compile_port.key)
        ops = {v: k for k, v in compile_port.OPS.items()}
        pairs = [(ops[op], arg) for op, arg in zip(program[::2], program[1::2])]
        # List 2, with a bit for the way's option 0 and one for the branch's option 1.
        self.assertIn(('PORT_CULPRIT', 2 << 8 | 0b11), pairs)
        self.assertEqual(checks, [dict(cursor=[14, 0xF683, 1], node='fixture', list=2, count=5,
                                       consumed=0, options=[0, 1], results={0: [0], 1: [1]})])
        self.assertEqual([p['text'] for p in pages if p['text']], ['\x16x\x10', '\x16y\x10'])

    def test_one_answer_runs_through_the_choices_after_the_check(self):
        # $00:A414 takes option min($0B9A - 1, count - 1) and $00:A493 takes that option + 1 off
        # again, so a result the first choice cannot hold falls through its last option into the
        # next choice. The port keeps the raw result in gChosen, so the last option is taken for
        # every result the chain carries past it.
        events, outer, inner = [], [], []
        def add(where, op, **kwargs):
            cursor = dict(bank=14, address=0xF680 + 16 * len(where) + len(where), bit_buffer=1)
            where.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))
        add(events, 'control', token=0x103B, arguments=[dict(value=4)])
        add(events, 'control', token=0x103B, arguments=[dict(value=0x22)])
        add(events, 'control', token=0x1027, arguments=[dict(value=100), dict(value=1)])
        add(events, 'choice', token=0x1053, selected_option=0,
            options=[dict(option_index=i, preview=[]) for i in range(5)])
        add(events, 'text', text='x', glyph_codes=[1])
        add(events, 'control', token=0x1025)
        # The fifth option of the first choice runs on into a choice of two.
        add(outer, 'choice', token=0x1050, selected_option=0,
            options=[dict(option_index=i, preview=[]) for i in range(2)])
        add(outer, 'text', text='y', glyph_codes=[2])
        add(outer, 'control', token=0x1025)
        add(inner, 'text', text='z', glyph_codes=[3])
        add(inner, 'control', token=0x1025)
        first, second = [14, 0xF680 + 48 + 3, 1], [14, 0xF680, 1]
        route = dict(names={}, events=events, branches=[
            dict(choice=dict(node='fixture', cursor=first, index=3), option=4, events=outer,
                 merge=None, parent=None),
            dict(choice=dict(node='fixture', cursor=second, index=0), option=1, events=inner,
                 merge=None, parent=0)])
        _, _, program, _, _, checks, _gates = extract(route, dict(resources=[dict(sfc_id=1, md_id=0)]),
                                              compile_port.OPS, compile_port.PUNCT, compile_port.key)
        ops = {v: k for k, v in compile_port.OPS.items()}
        pairs = [(ops[op], arg) for op, arg in zip(program[::2], program[1::2])]
        # The way takes the first option (result 0); the branches are results 5 and 6.
        self.assertIn(('PORT_CULPRIT', 2 << 8 | 0b1100001), pairs)
        self.assertEqual([arg for name, arg in pairs if name == 'PORT_ON_CHOICE'], [5, 6, 6])
        self.assertEqual([(c['cursor'], c['count'], c['consumed'], c['results']) for c in checks],
                         [(first, 5, 0, {0: [0], 4: [5, 6]}), (second, 2, 5, {0: [5], 1: [6]})])

    def test_ways_that_take_other_options_at_one_choice_get_their_own_page(self):
        # The cursor takes only the options a page lists (main.c: choice->movable). Two ways through
        # the same choice that take different options there must not share its page: the one placed
        # last used to set the list for both, and the other way could not take its own option.
        def item(op, address, **kw):
            return dict(node='fixture', event=dict(op=op, source_ready_cursor=dict(bank=1, address=address, bit_buffer=1), **kw))
        preview = [dict(op='text', text='o', glyph_codes=[9])]
        def choice(address, selected, count=2):
            return item('choice', address, token=0x1054, selected_option=selected,
                        options=[dict(option_index=i, preview=preview) for i in range(count)])
        def control(address, token, *args):
            return item('control', address, token=token, arguments=[dict(value=x) for x in args])
        events = [choice(0x9000, 0, 3), item('text', 0x9100, text='r', glyph_codes=[1]), control(0x9102, 0x1025)]
        ways = [[choice(0xB000, picked), item('text', 0xB100 + picked, text='w', glyph_codes=[2]), control(0xB110, 0x1025)]
                for picked in (0, 1)]
        route = dict(names={}, events=events, branches=[
            dict(choice=dict(node='fixture', cursor=[1, 0x9000, 1], index=0), option=1 + n, events=way, merge=None, parent=None)
            for n, way in enumerate(ways)])
        pages, _, program, *_ = extract(route, dict(resources=[dict(sfc_id=1, md_id=0)]),
                                        compile_port.OPS, compile_port.PUNCT, compile_port.key)
        shared = [p for p in pages if p.get('choice_options') and p['source'][0]['cursor']['address'] == 0xB000]
        self.assertEqual([[0], [1]], sorted(p['choice_movable'] for p in shared))
        self.assertEqual(2, len({tuple(p['key']) for p in shared}))
        route_page = next(p for p in pages if p.get('choice_options') and p['source'][0]['cursor']['address'] == 0x9000)
        self.assertEqual([0, 1, 2], route_page['choice_movable'])

    def test_every_choice_writes_the_choice_log(self):
        # $00:A49F: a drawn choice and one an answer decides both write their field's log (state
        # service $1F). The port logs gChosen, or for a chained one the answer less what the choices
        # before it in the chain took (bit 15, consumed << 11), with the count of options << 8.
        events, outer = [], []
        def add(where, op, **kwargs):
            cursor = dict(bank=14, address=0xF680 + 16 * len(where) + len(where), bit_buffer=1)
            where.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))
        preview = [dict(op='text', text='o', glyph_codes=[9])]
        add(events, 'choice', token=0x1054, selected_option=0, header_values=[7, 3, 4],
            options=[dict(option_index=i, preview=preview) for i in range(2)])
        add(events, 'text', text='w', glyph_codes=[4])
        add(events, 'control', token=0x1025)
        add(events, 'control', token=0x103B, arguments=[dict(value=4)])
        add(events, 'control', token=0x103B, arguments=[dict(value=0x22)])
        add(events, 'control', token=0x1027, arguments=[dict(value=100), dict(value=1)])
        add(events, 'choice', token=0x1053, selected_option=0, header_values=[159] + [23] * 5,
            options=[dict(option_index=i, preview=[]) for i in range(5)])
        add(events, 'text', text='x', glyph_codes=[1])
        add(events, 'control', token=0x1025)
        add(outer, 'choice', token=0x1050, selected_option=0, header_values=[160, 23, 23],
            options=[dict(option_index=i, preview=[]) for i in range(2)])
        add(outer, 'text', text='y', glyph_codes=[2])
        add(outer, 'control', token=0x1025)
        first = [14, 0xF680 + 16 * 6 + 6, 1]
        route = dict(names={}, events=events, branches=[
            dict(choice=dict(node='fixture', cursor=first, index=6), option=4, events=outer, merge=None, parent=None)])
        _, _, program, _, *_ = extract(route, dict(resources=[dict(sfc_id=1, md_id=0)]),
                                       compile_port.OPS, compile_port.PUNCT, compile_port.key)
        ops = {v: k for k, v in compile_port.OPS.items()}
        pairs = [(ops[op], arg) for op, arg in zip(program[::2], program[1::2])]
        at = pairs.index(('PORT_CHOICE', 0))
        self.assertEqual(pairs[at + 1:at + 3], [('PORT_CHOICE_LOG', 7 | 2 << 8), ('CLEAR', 0)])
        self.assertEqual([arg for name, arg in pairs if name == 'PORT_CHOICE_LOG'],
                         [7 | 2 << 8, 159 | 5 << 8 | 0x8000, 160 | 2 << 8 | 0x8000 | 5 << 11])

    def test_a_chained_choice_whose_options_have_text_draws_no_menu(self):
        # Nothing is drawn while $0B9A is not zero ($00:A458/$A77A), whatever text the options carry
        # of their own: two of $0E:E6DA's five options have some, and the build stopped on it.
        events = []
        def add(op, **kwargs):
            cursor = dict(bank=14, address=0xE6CA + len(events), bit_buffer=1)
            events.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))
        add('control', token=0x103B, arguments=[dict(value=4)])
        add('control', token=0x103B, arguments=[dict(value=0x21)])
        add('control', token=0x1027, arguments=[dict(value=100), dict(value=1)])
        text = [dict(op='text', text='o', glyph_codes=[9])]
        add('choice', token=0x1053, selected_option=1,
            options=[dict(option_index=i, preview=text if i in (2, 3) else []) for i in range(5)])
        pages, _, program, _, _, checks, _gates = extract(dict(names={}, events=events),
            dict(resources=[dict(sfc_id=1, md_id=0)]), compile_port.OPS, compile_port.PUNCT, compile_port.key)
        ops = {v: k for k, v in compile_port.OPS.items()}
        pairs = [(ops[op], arg) for op, arg in zip(program[::2], program[1::2])]
        self.assertIn(('PORT_CULPRIT', 1 << 8 | 1 << 1), pairs)
        self.assertEqual([c['cursor'] for c in checks], [[14, 0xE6CD, 1]])
        self.assertEqual([p for p in pages if 'choice_options' in p], [])

    def test_a_chain_ends_at_the_next_name_check(self):
        # The fifth option of $0E:E6DA sends the route back to the entry, and the check there writes
        # $0B9A anew: the choice after it belongs to that answer, not to this one.
        events, again = [], []
        def add(where, op, **kwargs):
            cursor = dict(bank=14, address=0xE6CA + 16 * len(where) + len(where), bit_buffer=1)
            where.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))
        add(events, 'control', token=0x103B, arguments=[dict(value=4)])
        add(events, 'control', token=0x103B, arguments=[dict(value=0x21)])
        add(events, 'control', token=0x1027, arguments=[dict(value=100), dict(value=1)])
        add(events, 'choice', token=0x1053, selected_option=1,
            options=[dict(option_index=i, preview=[]) for i in range(5)])
        add(events, 'text', text='x', glyph_codes=[1])
        add(events, 'control', token=0x1025)
        add(again, 'control', token=0x103B, arguments=[dict(value=4)])
        add(again, 'control', token=0x103B, arguments=[dict(value=0x21)])
        add(again, 'choice', token=0x1053, selected_option=1,
            options=[dict(option_index=i, preview=[]) for i in range(5)])
        add(again, 'text', text='y', glyph_codes=[2])
        add(again, 'control', token=0x1025)
        first = [14, 0xE6CA + 48 + 3, 1]
        route = dict(names={}, events=events, branches=[
            dict(choice=dict(node='fixture', cursor=first, index=3), option=4, events=again,
                 merge=None, parent=None)])
        _, _, program, _, _, checks, _gates = extract(route, dict(resources=[dict(sfc_id=1, md_id=0)]),
                                              compile_port.OPS, compile_port.PUNCT, compile_port.key)
        ops = {v: k for k, v in compile_port.OPS.items()}
        pairs = [(ops[op], arg) for op, arg in zip(program[::2], program[1::2])]
        # The last option is the way back to the entry, so it stands for result 4 and nothing deeper;
        # the entry it goes back to is a check of its own, with a chain of its own.
        self.assertIn(('PORT_CULPRIT', 1 << 8 | 0b10010), pairs)
        self.assertEqual([(c['cursor'], c['consumed'], c['results']) for c in checks],
                         [(first, 0, {1: [1], 4: [4]}), ([14, 0xE6CA + 16 * 2 + 2, 1], 0, {1: [1]})])

    def test_a_checked_name_on_a_later_page_than_its_check_stops_the_build(self):
        # The name is in RAM for the rest of the play but not in the bookmark, so a resume at a
        # later page would show nothing (docs/profile.md).
        events = []
        def add(op, **kwargs):
            cursor = dict(bank=14, address=0xF680 + len(events), bit_buffer=1)
            events.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))
        add('control', token=0x103B, arguments=[dict(value=4)])
        add('control', token=0x103B, arguments=[dict(value=0x22)])
        add('control', token=0x1027, arguments=[dict(value=100), dict(value=1)])
        add('choice', token=0x1053, selected_option=0,
            options=[dict(option_index=i, preview=[]) for i in range(5)])
        add('text', text='x', glyph_codes=[1])
        add('control', token=0x1025)
        add('control', token=0x101F)
        add('text', text='y', glyph_codes=[2])
        with self.assertRaises(ValueError):
            extract(dict(names={}, events=events), dict(resources=[dict(sfc_id=1, md_id=0)]),
                    compile_port.OPS, compile_port.PUNCT, compile_port.key)

    def test_option_text_after_1016_is_not_shown_again(self):
        events = []
        def add(op, **kwargs):
            cursor = dict(bank=9, address=0x9BCE + len(events), bit_buffer=1)
            events.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))
        add('control', token=0x1016)
        add('control', token=0x1060)
        add('text', text='xx', glyph_codes=[1, 2])
        add('control', token=0x1059)
        add('control', token=0x1015)
        add('control', token=0x103A, arguments=[dict(value=34)])
        add('text', text='y', glyph_codes=[3])
        add('control', token=0x1058)
        pages, _, program, _, *_ = extract(dict(names={}, events=events),
            dict(resources=[dict(sfc_id=1, md_id=0)]), compile_port.OPS, compile_port.PUNCT, compile_port.key)
        self.assertEqual([page['runs'] for page in pages], [[[3], '。\n']])

    def test_source_text_pacing_and_punctuation_suppression_are_independent(self):
        events = []
        def add(op, **kwargs):
            cursor = dict(bank=10, address=0xB19A + len(events), bit_buffer=1)
            events.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))
        add('control', token=0x1006, argument_descriptor=dict(effect_id=16))
        add('text', text='xx', glyph_codes=[1, 2])
        add('control', token=0x1002, argument_descriptor=dict(effect_id=13))
        add('control', token=0x1058)
        add('control', token=0x1000, arguments=[dict(value=5)])
        add('control', token=0x100E)
        add('text', text='y', glyph_codes=[3])
        add('control', token=0x1003, argument_descriptor=dict(effect_id=13))
        add('control', token=0x1058)
        add('control', token=0x1004, argument_descriptor=dict(effect_id=14))
        add('text', text='z', glyph_codes=[4])
        pages, _, program, _, *_ = extract(dict(names={}, events=events),
            dict(resources=[dict(sfc_id=1, md_id=0)]), compile_port.OPS, compile_port.PUNCT, compile_port.key)
        self.assertEqual([page['runs'] for page in pages],
                         [['\x12\x03', [1, 2], '。'], ['\x01', [3], '\x12\x01', '。\n', '\x12\x01', [4]]])
        self.assertEqual([arg for op, arg in zip(program[::2], program[1::2]) if op == compile_port.OPS['WAIT']], [50])

        # An explicit normal-speed command still anchors its page for SRAM resumes.
        del events[3:]
        add('control', token=0x1025)
        add('control', token=0x1004, argument_descriptor=dict(effect_id=14))
        add('text', text='z', glyph_codes=[4])
        pages, _, _, _, *_ = extract(dict(names={}, events=events),
            dict(resources=[dict(sfc_id=1, md_id=0)]), compile_port.OPS, compile_port.PUNCT, compile_port.key)
        self.assertEqual([page['runs'][0] for page in pages], ['\x12\x03', '\x12\x01'])
        self.assertEqual(pages[1]['key'], list(compile_port.key(events[4]['event']['source_ready_cursor'])))

    def test_a_chain_marker_does_not_take_the_clear_out_of_the_punctuation_s_reach(self):
        """The '。' hands its wait to the page clear over a $1015, as it does with the clear next."""
        def pages(between):
            events = []
            for op, kwargs in [('text', dict(text='x', glyph_codes=[1])), ('control', dict(token=0x1058)),
                               *[('control', dict(token=token, arguments=[dict(value=0)])) for token in between],
                               ('control', dict(token=0x1025)), ('text', dict(text='y', glyph_codes=[2]))]:
                cursor = dict(bank=10, address=0xB19A + len(events), bit_buffer=1)
                events.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))
            built, _, _, _, *_ = extract(dict(names={}, events=events),
                dict(resources=[dict(sfc_id=1, md_id=0)]), compile_port.OPS, compile_port.PUNCT, compile_port.key)
            return built[0]['runs']

        # Measured at $09:9ADE (the way $09:9838=B): one wait there, and the page icon on it.
        self.assertEqual(pages(()), [[1], '。', '\x10'])
        self.assertEqual(pages((0x1015,)), [[1], '。', '\x10'])
        self.assertEqual(pages((0x1016, 0x1015)), [[1], '。', '\x10'])
        # Any other command between them is reached through the punctuation's own wait, and the
        # clear waits again after it.
        self.assertEqual(pages((0x1044,)), [[1], '。\n', '\x10'])

    def test_a_key_wait_right_after_punctuation_is_the_only_wait(self):
        """The punctuation hands its wait and its new line to a $100D straight after it ($00:A197, $A272)."""
        def pages(quoted, between=()):
            events = []
            for op, kwargs in [*([('control', dict(token=0x1060))] if quoted else []),
                               ('text', dict(text='x', glyph_codes=[1])), ('control', dict(token=0x1058)),
                               *[('control', dict(token=token, arguments=[dict(value=0)])) for token in between],
                               ('control', dict(token=0x100D)), ('text', dict(text='y', glyph_codes=[2]))]:
                cursor = dict(bank=8, address=0xBD00 + len(events), bit_buffer=1)
                events.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))
            built, _, _, _, *_ = extract(dict(names={}, events=events),
                dict(resources=[dict(sfc_id=1, md_id=0)]), compile_port.OPS, compile_port.PUNCT, compile_port.key)
            return [page['runs'] for page in built]

        # Measured on the way $06:A320=B ($08:BD02): the source waits once at each such pair.
        self.assertEqual(pages(True), [['「', [1], '。', '\x0b', [2]]])
        self.assertEqual(pages(False), [[[1], '。', '\x0b', [2]]])
        # Any other command between them leaves the punctuation its own wait (and new line).
        self.assertEqual(pages(False, (0x1044,)), [[[1], '。\n', '\x0b', [2]]])

    def test_fades_wait_for_the_measured_time_from_input_per_run(self):
        events = []
        def add(token, address, *values):
            cursor = dict(bank=6, address=address, bit_buffer=1, lorom=f'$06:{address:04X}')
            events.append(dict(node='fixture', event=dict(op='control', token=token, source_ready_cursor=cursor,
                                                          arguments=[dict(value=v) for v in values])))
        for _ in range(2):
            add(0x1028, 0x8000, 122)
            add(0x1027, 0x8002, 122, 1)
        timing = {'$06:8000': 13, '$06:8002': 57, '$06:8002#2': 70}
        _, _, program, _, *_ = extract(dict(names={}, events=events),
            dict(resources=[dict(sfc_id=1, md_id=0)], from_input_frames=timing), compile_port.OPS,
            compile_port.PUNCT, compile_port.key)
        ops = {v: k for k, v in compile_port.OPS.items()}
        pairs = [(ops[op], arg) for op, arg in zip(program[::2], program[1::2])]
        delays = [(pairs[i + 1][0], arg) for i, (op, arg) in enumerate(pairs) if op == 'PORT_INPUT_DELAY']
        self.assertEqual(delays, [('FADEOUT', 13), ('FADEIN', 57), ('FADEIN', 70)])

    def test_fixed_choice_retains_options_without_executing_their_effects(self):
        c=dict(bank=1,address=0x9000,bit_buffer=1)
        preview=[dict(op='text',text='fixture',glyph_codes=[1,2]),dict(op='control',token=0x1058)]
        route=dict(names={},events=[dict(node='fixture',event=dict(op='choice',token=0x1054,
            source_ready_cursor=c,selected_option=1,
            options=[dict(option_index=i,preview=preview) for i in range(2)]))])
        pages, deferred, program, pcs, *_ = extract(route,dict(resources=[dict(sfc_id=1,md_id=0)]),compile_port.OPS,compile_port.PUNCT,compile_port.key)
        self.assertEqual(pages[0]['choice_selected'],1)
        self.assertEqual(pages[0]['choice_options'][1],[[0x68f],[1,2],'。\n'])
        self.assertEqual(program[pcs[0]:pcs[0]+4],[compile_port.OPS['PORT_CHOICE'],0,compile_port.OPS['CLEAR'],0])
        self.assertEqual(deferred,[])

    def test_source_choice_starts_a_new_page_and_keeps_breaks_at_effects(self):
        events=[]
        def add(op, **kw):
            events.append(dict(node='fixture',event=dict(op=op,source_ready_cursor=dict(bank=1,address=0x9000+len(events),bit_buffer=1),**kw)))
        add('text',text='a',glyph_codes=[1])
        add('control',token=0x1058,arguments=[])
        add('control',token=0x1000,arguments=[dict(value=1)])
        add('text',text='b',glyph_codes=[2])
        add('choice',token=0x1054)
        add('text',text='c',glyph_codes=[3])
        add('control',token=0x100D,arguments=[])
        add('control',token=0x100E,arguments=[])
        pages, _, _, _, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0)]),compile_port.OPS,compile_port.PUNCT,compile_port.key)
        self.assertEqual([p['continuation'] for p in pages],[False,True,False])
        self.assertEqual(pages[0]['runs'][-1],'。\n')
        # The source breaks the line before it waits ($00:A29F).
        self.assertEqual(pages[2]['runs'][-2:],[[3],'\n'])

    def test_wait_before_a_page_clear_becomes_the_page_wait(self):
        # The source clear waits instead of the punctuation, with the page cursor, when the clear is
        # the punctuation's very next token. A command between them (the $1028 below) leaves the
        # punctuation its own wait, and the clear still waits after it ($00:A1BA, $AC7F).
        events=[]
        def add(op, **kw):
            events.append(dict(node='fixture',event=dict(op=op,source_ready_cursor=dict(bank=1,address=0x9100+len(events),bit_buffer=1),**kw)))
        add('text',text='a',glyph_codes=[1])
        add('control',token=0x1058,arguments=[])
        add('text',text='b',glyph_codes=[2])
        add('control',token=0x1058,arguments=[])
        add('control',token=0x1025)
        add('text',text='c',glyph_codes=[3])
        add('control',token=0x1060,arguments=[])
        add('text',text='d',glyph_codes=[4])
        add('control',token=0x1058,arguments=[])
        add('control',token=0x1025)
        add('text',text='e',glyph_codes=[5])
        add('control',token=0x1059,arguments=[])
        add('control',token=0x1028,arguments=[dict(value=100)])
        add('control',token=0x1025)
        add('text',text='f',glyph_codes=[6])
        add('control',token=0x100D,arguments=[])
        add('control',token=0x1025)
        add('text',text='g',glyph_codes=[7])
        add('control',token=0x1058,arguments=[])
        add('conditional_jump',token=0x1010)
        add('control',token=0x1025)
        # A suppressed wait and a timed wait: the clear still waits, after it.
        add('text',text='h',glyph_codes=[8])
        add('control',token=0x1002,arguments=[])
        add('control',token=0x1058,arguments=[])
        add('control',token=0x1000,arguments=[dict(value=1)])
        add('control',token=0x1025)
        # $103B/7 skips the next clear's wait.
        add('text',text='i',glyph_codes=[9])
        add('control',token=0x103B,arguments=[dict(value=7)])
        add('control',token=0x1025)
        # A line wait before a text choice.
        add('text',text='j',glyph_codes=[10])
        add('control',token=0x1058,arguments=[])
        add('choice',token=0x1054,options=[dict(option_index=0,preview=[dict(op='text',text='k',glyph_codes=[11])])],selected_option=0)
        pages, _, _, _, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0)]),compile_port.OPS,compile_port.PUNCT,compile_port.key)
        self.assertEqual([p['runs'] for p in pages if p['runs']],[
            [[1],'。\n',[2],'。','\x10'], [[3],'「',[4],'。','\x10'], [[5],'」\n'], ['\x10'], [[6],'\x10'], [[7],'。','\x10'],
            [[8],'。'], ['\x10'], [[9]], [[10],'。\x11']])
        # Both clears that wait on their own page go on with the screen the page before them left.
        self.assertEqual([i for i, page in enumerate(pages) if page['continuation']], [3, 7])

    def test_a_speed_reset_between_a_wait_and_the_clear_stays_out_of_the_buffer(self):
        # $1002 takes itself back out of the source's page buffer ($00:99FD), so the clear is still
        # the punctuation's next token: the clear waits, with the page cursor, and the punctuation
        # does not ($0D:9BAE in the route).
        events=[]
        def add(op, **kw):
            events.append(dict(node='fixture',event=dict(op=op,source_ready_cursor=dict(bank=1,address=0x9200+len(events),bit_buffer=1),**kw)))
        add('text',text='a',glyph_codes=[1])
        add('control',token=0x1058,arguments=[])
        add('control',token=0x1002,arguments=[])
        add('control',token=0x1025)
        add('text',text='b',glyph_codes=[2])
        pages, _, _, _, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0)]),compile_port.OPS,compile_port.PUNCT,compile_port.key)
        self.assertEqual([p['runs'] for p in pages if p['runs']], [[[1],'。','\x10'], [[2]]])

    def runtime_flag_route(self, with_way=True):
        """A route that reads a working flag a way of its own brings in: the source's shape at
        $08:B154, where the flag sends the story past the offer the route makes there."""
        events = []

        def add(node, index, op, address, **kwargs):
            cursor = dict(bank=8, address=address, bit_buffer=1)
            events.append(dict(node=node, event_index=index,
                               event=dict(op=op, source_ready_cursor=cursor, **kwargs)))

        add('here', 0, 'text', 0x9000, text='a', glyph_codes=[1])
        add('here', 1, 'control', 0x9002, token=0x1022, arguments=[dict(value=16)])
        add('here', 2, 'control', 0xB150, token=0x1025)
        add('here', 3, 'conditional_jump', 0xB154, token=0x1012, condition_value=16,
            true_target=dict(target_node_id='after'))
        add('here', 4, 'text', 0xB162, text='b', glyph_codes=[2])
        add('here', 5, 'control', 0xB164, token=0x1025)
        add('after', 0, 'text', 0xB1C0, text='c', glyph_codes=[3])
        ways = [dict(choice=dict(node='here', cursor=[8, 0xB154, 1], index=3), option=None,
                     condition=dict(flag=16, persistent=[], working=[16], set=True),
                     target='after', nodes=[], decisions=[], events=[],
                     merge=dict(node='after', index=6), endpoint=None, parent=None,
                     runtime_working=[16])]
        return dict(names={}, events=events, runtime_working=[16],
                    branches=ways if with_way else [])

    def test_a_working_flag_a_way_brings_in_is_set_and_read_while_playing(self):
        pages, _deferred, program, pcs, *_ = extract(
            self.runtime_flag_route(), dict(resources=[dict(sfc_id=1, md_id=0)]),
            compile_port.OPS, compile_port.PUNCT, compile_port.key)
        self.assertEqual(['a', 'b', 'c'], [page['text'][0] for page in pages])
        sets = [i for i in range(0, len(program), 2) if program[i] == compile_port.OPS['PORT_SET_WORK']]
        tests = [i for i in range(0, len(program), 2) if program[i] == compile_port.OPS['PORT_IF_WORK']]
        self.assertEqual([16], [program[at + 1] for at in sets])
        self.assertEqual([16], [program[at + 1] for at in tests])
        # With the flag set the test falls through to the GOTO, into the way's code; the way itself
        # walks nothing of its own here, so it goes straight on with the route past the offer.
        self.assertEqual(compile_port.OPS['GOTO'], program[tests[0] + 2])
        way = program[tests[0] + 3]
        self.assertEqual(compile_port.OPS['GOTO'], program[way])
        self.assertEqual(pcs[2], program[way + 1])
        # The page the test stands in resumes at it, so a bookmark there reads the flag again.
        self.assertEqual(tests[0], pcs[1])

    def test_a_way_whose_side_has_the_flag_clear_is_read_the_other_way_round(self):
        # The code the way leaves carries the flag, so its own side is the one without it.
        route = self.runtime_flag_route()
        route['branches'][0]['condition'] = dict(flag=16, persistent=[], working=[16], set=False)
        _pages, _deferred, program, *_ = extract(
            route, dict(resources=[dict(sfc_id=1, md_id=0)]),
            compile_port.OPS, compile_port.PUNCT, compile_port.key)
        tests = [i for i in range(0, len(program), 2)
                 if program[i] == compile_port.OPS['PORT_IF_NOT_WORK']]
        self.assertEqual([16], [program[at + 1] for at in tests])
        self.assertNotIn(compile_port.OPS['PORT_IF_WORK'], program[0::2])

    def test_a_working_flag_a_bookmark_cannot_hold_stops_the_build(self):
        route = self.runtime_flag_route()
        route['runtime_working'] = [40]
        route['events'][1]['event']['arguments'] = [dict(value=40)]
        route['events'][3]['event']['condition_value'] = 40
        route['branches'][0]['condition'] = dict(flag=40, persistent=[], working=[40], set=True)
        with self.assertRaisesRegex(ValueError, 'past the 32'):
            extract(route, dict(resources=[dict(sfc_id=1, md_id=0)]),
                    compile_port.OPS, compile_port.PUNCT, compile_port.key)

    def test_a_working_flag_condition_with_no_way_behind_it_stops_the_build(self):
        # Nothing may be left to the compiler's own reading of a flag the runtime carries.
        with self.assertRaisesRegex(ValueError, 'needs the way behind it'):
            extract(self.runtime_flag_route(with_way=False), dict(resources=[dict(sfc_id=1, md_id=0)]),
                    compile_port.OPS, compile_port.PUNCT, compile_port.key)

    def test_a_page_with_a_later_plays_gate_resumes_at_the_gate(self):
        # The source saves a page at its clear, before the gate, so a bookmark of a later play has to
        # read the gate again: the page's resume position is the PORT_IF_FLAG, not its text.
        events, branch = [], []
        def add(where, op, address, **kwargs):
            cursor = dict(bank=6, address=address, bit_buffer=1)
            where.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))

        add(events, 'text', 0x9000, text='a', glyph_codes=[1])
        add(events, 'control', 0x9002, token=0x1025)
        add(events, 'conditional_jump', 0x9488, token=0x1010, condition_value=51,
            true_target=dict(target_node_id='way'))
        add(events, 'text', 0x949E, text='b', glyph_codes=[2])
        add(events, 'control', 0x94A0, token=0x1025)
        add(events, 'text', 0x9522, text='c', glyph_codes=[3])
        add(branch, 'text', 0xEF08, text='d', glyph_codes=[4])
        route = dict(names={}, events=events, branches=[dict(
            choice=dict(node='fixture', cursor=[6, 0x9488, 1], index=2), option=None,
            condition=dict(flag=51, persistent=[1, 51]), target='way', nodes=['way'], decisions=[],
            events=branch, merge=dict(node='fixture', index=4), endpoint=None, parent=None)])
        pages, _deferred, program, pcs, _chapters, _names, gates = extract(
            route, dict(resources=[dict(sfc_id=1, md_id=0)]),
            compile_port.OPS, compile_port.PUNCT, compile_port.key)
        gate = [i for i in range(0, len(program), 2) if program[i] == compile_port.OPS['PORT_IF_FLAG']]
        self.assertEqual(len(gate), 1)
        self.assertEqual(program[gate[0] + 1], 51)
        # The page the gate is in ('b') resumes at it; the pages around it resume at their own text.
        self.assertEqual([p['text'][0] for p in pages], ['a', 'b', 'c', 'd'])
        self.assertEqual(pcs[1], gate[0])
        self.assertLess(gate[0], pcs[2])
        self.assertNotEqual(pcs[0], gate[0])
        # And the build says that page, so that a run of the way can start there (check_branches.py).
        self.assertEqual(gates, [dict(cursor=[6, 0x9488, 1], page=1)])

    def test_a_gate_with_a_page_clear_after_it_keeps_the_page_before_it(self):
        # $06:98CA: the clear of the page before, the gate, then another clear and the next page.
        # The source saves that next page at the second clear, past the condition, so neither side
        # reads the gate again there - the way's run starts at the page before the gate.
        events, branch = [], []
        def add(where, op, address, **kwargs):
            cursor = dict(bank=6, address=address, bit_buffer=1)
            where.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))

        add(events, 'text', 0x9000, text='a', glyph_codes=[1])
        add(events, 'control', 0x9002, token=0x1025)
        add(events, 'conditional_jump', 0x98CA, token=0x1012, condition_value=5,
            true_target=dict(target_node_id='way'))
        add(events, 'control', 0x98D0, token=0x1025)
        add(events, 'text', 0x98E2, text='b', glyph_codes=[2])
        add(branch, 'text', 0xF17A, text='c', glyph_codes=[3])
        route = dict(names={}, events=events, runtime_working=[5], branches=[dict(
            choice=dict(node='fixture', cursor=[6, 0x98CA, 1], index=2), option=None,
            condition=dict(flag=5, persistent=[], working=[5], set=True), target='way',
            nodes=['way'], decisions=[], events=branch, merge=None, endpoint=None, parent=None)])
        pages, _deferred, program, pcs, _chapters, _names, gates = extract(
            route, dict(resources=[dict(sfc_id=1, md_id=0)]),
            compile_port.OPS, compile_port.PUNCT, compile_port.key)
        gate = next(i for i in range(0, len(program), 2)
                    if program[i] == compile_port.OPS['PORT_IF_WORK'])
        where = {page['text'][0]: n for n, page in enumerate(pages)}
        self.assertGreater(pcs[where['b']], gate)           # page 'b' is saved past the gate
        # So the page the build names is one before it, which a run of the way starts at.
        self.assertEqual([g['cursor'] for g in gates], [[6, 0x98CA, 1]])
        self.assertLessEqual(pcs[gates[0]['page']], gate)

    def test_a_later_plays_gate_inside_a_branch_is_compiled(self):
        # The fourth gate ($08:A724) stands in the room's way, not on the fixed route: the way of a
        # later play behind it is wired up while the branch that carries the condition is compiled.
        events, room, way = [], [], []
        def add(where, op, address, **kwargs):
            cursor = dict(bank=6, address=address, bit_buffer=1)
            where.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))

        add(events, 'text', 0x8400, text='a', glyph_codes=[1])
        add(events, 'choice', 0x8480, selected_option=0, options=[
            dict(option_index=0, preview=[dict(op='text', glyph_codes=[2])]),
            dict(option_index=1, preview=[dict(op='text', glyph_codes=[3])])])
        add(events, 'text', 0x84C8, text='b', glyph_codes=[4])
        add(room, 'control', 0xA70C, token=0x1025)
        add(room, 'text', 0xA70E, text='c', glyph_codes=[5])
        add(room, 'conditional_jump', 0xA724, token=0x1011, condition_value=51,
            true_target=dict(target_node_id='fixture'))
        add(room, 'control', 0xA7A6, token=0x1025)
        add(room, 'text', 0xA7A8, text='d', glyph_codes=[6])
        add(way, 'control', 0xEE44, token=0x1025)
        add(way, 'text', 0xEE46, text='e', glyph_codes=[7])
        route = dict(names={}, events=events, branches=[
            dict(choice=dict(node='fixture', cursor=[6, 0x8480, 1], index=1), option=1,
                 target='room', nodes=['room'], decisions=[], events=room,
                 merge=None, endpoint=dict(node='room'), parent=None),
            dict(choice=dict(node='fixture', cursor=[6, 0xA724, 1], index=2), option=None,
                 condition=dict(flag=51, persistent=[1, 51]), target='way', nodes=['way'],
                 decisions=[], events=way, merge=None, endpoint=dict(node='way'), parent=0)])
        pages, _deferred, program, pcs, _chapters, _names, gates = extract(
            route, dict(resources=[dict(sfc_id=1, md_id=0)]),
            compile_port.OPS, compile_port.PUNCT, compile_port.key)
        gate = [i for i in range(0, len(program), 2) if program[i] == compile_port.OPS['PORT_IF_FLAG']]
        self.assertEqual(len(gate), 1)
        self.assertEqual(program[gate[0] + 1], 51)
        # The way's page is compiled, and the page the gate is in ('c') resumes at the gate. The
        # branch's own clear waits for input on the text the choice left ($00:AC7F).
        self.assertEqual([p['text'][:1] for p in pages], ['a', '', 'b', '\x10', 'c', 'd', 'e'])
        self.assertEqual(pcs[4], gate[0])
        # A run of the way starts at that page, which is in the room's way and not on the route.
        self.assertEqual(gates, [dict(cursor=[6, 0xA724, 1], page=4)])
        # The GOTO after the gate goes to the way's code, which comes after the room's.
        self.assertEqual(program[gate[0] + 2], compile_port.OPS['GOTO'])
        self.assertGreater(program[gate[0] + 3], gate[0])

    def test_a_later_plays_gate_inside_a_branch_of_a_branch_is_compiled(self):
        # The seventh gate ($09:804C) stands in a way that a choice inside another way opens, so the
        # branch that carries the condition is not compiled in the first round: the gate waits for
        # its state instead of stopping the build.
        events, outer, inner, way = [], [], [], []
        def add(where, op, address, **kwargs):
            cursor = dict(bank=6, address=address, bit_buffer=1)
            where.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))

        def choice(where, address):
            add(where, 'choice', address, selected_option=0, options=[
                dict(option_index=0, preview=[dict(op='text', glyph_codes=[2])]),
                dict(option_index=1, preview=[dict(op='text', glyph_codes=[3])])])

        add(events, 'text', 0x8400, text='a', glyph_codes=[1])
        choice(events, 0x8480)
        add(events, 'text', 0x84C8, text='b', glyph_codes=[4])
        add(outer, 'control', 0xA70C, token=0x1025)
        add(outer, 'text', 0xA70E, text='c', glyph_codes=[5])
        choice(outer, 0xA780)
        add(outer, 'control', 0xA7A6, token=0x1025)
        add(outer, 'text', 0xA7A8, text='d', glyph_codes=[6])
        add(inner, 'control', 0x8020, token=0x1025)
        add(inner, 'text', 0x8022, text='e', glyph_codes=[7])
        add(inner, 'conditional_jump', 0x804C, token=0x1011, condition_value=44,
            true_target=dict(target_node_id='fixture'))
        add(inner, 'control', 0x8060, token=0x1025)
        add(inner, 'text', 0x8062, text='f', glyph_codes=[8])
        add(way, 'control', 0x8100, token=0x1025)
        add(way, 'text', 0x8102, text='g', glyph_codes=[9])
        route = dict(names={}, events=events, branches=[
            dict(choice=dict(node='fixture', cursor=[6, 0x8480, 1], index=1), option=1,
                 target='outer', nodes=['outer'], decisions=[], events=outer,
                 merge=None, endpoint=dict(node='outer'), parent=None),
            dict(choice=dict(node='fixture', cursor=[6, 0xA780, 1], index=2), option=1,
                 target='inner', nodes=['inner'], decisions=[], events=inner,
                 merge=None, endpoint=dict(node='inner'), parent=0),
            dict(choice=dict(node='fixture', cursor=[6, 0x804C, 1], index=2), option=None,
                 condition=dict(flag=44, persistent=[1, 44]), target='way', nodes=['way'],
                 decisions=[], events=way, merge=None, endpoint=dict(node='way'), parent=1)])
        pages, _deferred, program, pcs, *_ = extract(route, dict(resources=[dict(sfc_id=1, md_id=0)]),
            compile_port.OPS, compile_port.PUNCT, compile_port.key)
        gate = [i for i in range(0, len(program), 2) if program[i] == compile_port.OPS['PORT_IF_FLAG']]
        self.assertEqual(len(gate), 1)
        self.assertEqual(program[gate[0] + 1], 44)
        # The way behind the gate has its page, and the GOTO after the gate goes to its code.
        self.assertEqual([p['text'][:1] for p in pages][-1], 'g')
        self.assertEqual(program[gate[0] + 2], compile_port.OPS['GOTO'])
        self.assertGreater(program[gate[0] + 3], gate[0])

    def test_a_later_plays_gate_no_way_reaches_stops_the_build(self):
        # A condition whose own code is never compiled is a way the build cannot place: it is not
        # left waiting for ever.
        events, orphan, way = [], [], []
        def add(where, op, address, **kwargs):
            cursor = dict(bank=6, address=address, bit_buffer=1)
            where.append(dict(node='fixture', event=dict(op=op, source_ready_cursor=cursor, **kwargs)))

        add(events, 'text', 0x8400, text='a', glyph_codes=[1])
        add(orphan, 'conditional_jump', 0x804C, token=0x1011, condition_value=44,
            true_target=dict(target_node_id='fixture'))
        add(way, 'text', 0x8102, text='g', glyph_codes=[9])
        route = dict(names={}, events=events, branches=[
            dict(choice=dict(node='fixture', cursor=[6, 0x804C, 1], index=0), option=None,
                 condition=dict(flag=44, persistent=[1, 44]), target='way', nodes=['way'],
                 decisions=[], events=way, merge=None, endpoint=dict(node='way'), parent=None)])
        with self.assertRaisesRegex(ValueError, 'not compiled'):
            extract(route, dict(resources=[dict(sfc_id=1, md_id=0)]),
                    compile_port.OPS, compile_port.PUNCT, compile_port.key)

    def test_multiple_people_survive_add_remove_and_animation(self):
        events=[]
        def cmd(t,*args):
            events.append(dict(event=dict(op='control',token=t,arguments=[dict(value=v) for v in args],source_ready_cursor=dict(bank=1,address=0x8000+len(events),bit_buffer=1))))
        def text():
            events.append(dict(event=dict(op='text',text='x',glyph_codes=[1],source_ready_cursor=dict(bank=1,address=0x8000+len(events),bit_buffer=1))))
        cmd(0x1028,122);cmd(0x1031,35);cmd(0x1032,227);cmd(0x1027,122,7);text()
        cmd(0x102D,80,229);text();cmd(0x102E,80,229);text()
        cmd(0x102E,80,227);cmd(0x102D,80,228);text()
        sil=dict(resources=[dict(sfc_id=raw,steps=[dict(md_id=m,duration=2) for m in masks]) for raw,masks in [(35,[1]),(483,[2]),(485,[3,4]),(484,[5])]])
        pages, _, program, _, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=1,md_id=0),dict(sfc_id=7,md_id=1)]),compile_port.OPS,compile_port.PUNCT,compile_port.key,sil)
        self.assertEqual([p['scene']['silhouettes'] for p in pages],[[1,2],[1,2,4],[1,2],[1,5]])
        self.assertIn((compile_port.OPS['SILHOUETTE'], 1|0x4000),list(zip(program[::2],program[1::2])))

    def test_source_allocation_rejects_crowd_overlay_and_reuses_freed_blocks(self):
        events=[]
        def cmd(token,*args):
            events.append(dict(event=dict(op='control',token=token,arguments=[dict(value=v) for v in args])))
        def text():
            events.append(dict(event=dict(op='text',text='x',glyph_codes=[1],source_ready_cursor=dict(bank=1,address=0x8000+len(events),bit_buffer=1))))
        cmd(0x1031,57);text()
        cmd(0x102C,80,249);cmd(0x102B,80,248);text()
        cmd(0x1034,57);cmd(0x1031,248);text()
        sil=dict(resources=[dict(sfc_id=n,allocation_slots=slots,steps=[dict(md_id=n,duration=2)]) for n,slots in [(57,3),(249,3),(248,4)]])
        pages, _, _, _, *_ = extract(dict(names={},events=events),dict(resources=[]),compile_port.OPS,compile_port.PUNCT,compile_port.key,sil)
        self.assertEqual([p['scene']['silhouettes'] for p in pages],[[57],[57],[248]])

    def test_a_picture_effect_frees_the_people_before_the_next_load(self):
        def run(effect, last=0x1033):
            events=[]
            def cmd(token,*args):
                events.append(dict(event=dict(op='control',token=token,arguments=[dict(value=v) for v in args],source_ready_cursor=dict(bank=1,address=0x8000+len(events),bit_buffer=1))))
            def text():
                events.append(dict(event=dict(op='text',text='x',glyph_codes=[1],source_ready_cursor=dict(bank=1,address=0x8000+len(events),bit_buffer=1))))
            # A person of four graphics blocks, then (after the effect) one of three on the next picture.
            cmd(0x1028,122);cmd(0x1033,11);cmd(0x1027,122,31);text();cmd(0x1025)
            if effect is not None: cmd(0x103A,effect)
            cmd(last,16);cmd(0x1027,80,10);text()
            sil=dict(resources=[dict(sfc_id=n,allocation_slots=slots,steps=[dict(md_id=n-500,duration=2)]) for n,slots in [(523,4),(528,3)]])
            pages, _, _, _, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=31,md_id=0),dict(sfc_id=10,md_id=1)]),
                                  compile_port.OPS,compile_port.PUNCT,compile_port.key,sil)
            return [p['scene']['silhouettes'] for p in pages]
        # The shutter ($07) asks the source to free every person; the load after it finds the blocks free.
        self.assertEqual(run(7),[[23],[28]])
        # Without it the four blocks stay taken, and the source drops the load.
        self.assertEqual(run(None),[[23],[]])

    def test_scripted_swaps_draw_each_group_once_after_the_source_load_time(self):
        events=[]
        def cmd(token,*args):
            events.append(dict(event=dict(op='control',token=token,arguments=[dict(value=v) for v in args])))
        def text():
            events.append(dict(event=dict(op='text',text='x',glyph_codes=[1],source_ready_cursor=dict(bank=1,address=0x8000+len(events),bit_buffer=1))))
        cmd(0x1033,1);cmd(0x1033,5);text()
        # The stabbing's step: free the pose and its stock, load the next two, wait 10 frames ($1001).
        cmd(0x1036,1);cmd(0x1030,127,5);cmd(0x1033,2);cmd(0x102F,127,6);cmd(0x1001,10);text()
        sil=dict(resources=[dict(sfc_id=n+512,allocation_slots=slots,steps=[dict(md_id=n,duration=2)]) for n,slots in [(1,3),(5,1),(2,3),(6,1)]])
        _, deferred, program, _, *_ = extract(dict(names={},events=events),dict(resources=[]),compile_port.OPS,compile_port.PUNCT,compile_port.key,sil)
        ops=compile_port.OPS
        pairs=[(op,arg) for op,arg in zip(program[::2],program[1::2]) if op in (ops['SILHOUETTE'],ops['UNSILHOUETTE'],ops['WAIT'])]
        # One pass for the first pair; the frees together; the load time of four blocks less the MD's passes;
        # the new pair in one pass; the scenario's wait.
        self.assertEqual(pairs,[(ops['SILHOUETTE'],1|0x4000),(ops['SILHOUETTE'],5|0x8000),
                                (ops['UNSILHOUETTE'],1),(ops['UNSILHOUETTE'],5),
                                (ops['WAIT'],round(1.5+7.6*4)-13),
                                (ops['SILHOUETTE'],2|0x4000),(ops['SILHOUETTE'],6|0x8000),(ops['WAIT'],10)])
        self.assertEqual(deferred,[])

    def test_the_red_noise_takes_its_people_off_the_pictures_after_it(self):
        events=[]
        def cmd(token,*args):
            events.append(dict(event=dict(op='control',token=token,arguments=[dict(value=v) for v in args],source_ready_cursor=dict(bank=1,address=0x8000+len(events),bit_buffer=1))))
        def text():
            events.append(dict(event=dict(op='text',text='x',glyph_codes=[1],source_ready_cursor=dict(bank=1,address=0x8000+len(events),bit_buffer=1))))
        # On a black screen: a person, the noise ($1D; the person once more, which the source rejects),
        # its end ($00), then the next picture. The person is never freed, but the source shows it no more.
        cmd(0x1028,122);cmd(0x102B,127,59);cmd(0x103A,29);text();cmd(0x1025)
        cmd(0x102B,127,59);cmd(0x103A,29);text();cmd(0x1025)
        cmd(0x1028,127);cmd(0x103A,0);cmd(0x1027,122,10);text()
        sil=dict(resources=[dict(sfc_id=59,allocation_slots=2,steps=[dict(md_id=7,duration=2)])])
        pages, _, _, _, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=10,md_id=0)]),compile_port.OPS,compile_port.PUNCT,compile_port.key,sil)
        self.assertEqual([p['scene']['silhouettes'] for p in pages],[[],[],[]])
        self.assertEqual(pages[0]['scene']['noise'],1)

    def test_the_iris_closes_and_opens_after_its_picture(self):
        events=[]
        def cmd(token,*args):
            events.append(dict(event=dict(op='control',token=token,arguments=[dict(value=v) for v in args],source_ready_cursor=dict(bank=1,address=0x8000+len(events),bit_buffer=1))))
        def text():
            events.append(dict(event=dict(op='text',text='x',glyph_codes=[1],source_ready_cursor=dict(bank=1,address=0x8000+len(events),bit_buffer=1))))
        # A picture with a person, the iris closes ($0C); then $0D, a person loaded and the next picture.
        cmd(0x1028,122);cmd(0x102B,127,59);cmd(0x1027,122,10);text();cmd(0x1025)
        cmd(0x103A,12);text();cmd(0x1025)
        cmd(0x1028,127);cmd(0x103A,13);cmd(0x1031,60);cmd(0x1027,127,11);text()
        sil=dict(resources=[dict(sfc_id=n,allocation_slots=1,steps=[dict(md_id=m,duration=2)]) for n,m in [(59,7),(60,8)]])
        _, _, program, _, *_ = extract(dict(names={},events=events),dict(resources=[dict(sfc_id=10,md_id=0),dict(sfc_id=11,md_id=1)]),
                                compile_port.OPS,compile_port.PUNCT,compile_port.key,sil)
        ops=compile_port.OPS
        pairs=list(zip(program[::2],program[1::2]))
        # The runtime makes the frames from the picture and people on the screen: the closing and the
        # opening name nothing else.
        iris=[(op,arg) for op,arg in pairs if op==ops['PORT_IRIS']]
        self.assertEqual(iris,[(ops['PORT_IRIS'],0),(ops['PORT_IRIS'],0x8000)])
        # The opening follows its picture's BG.
        at=pairs.index((ops['PORT_IRIS'],0x8000))
        self.assertEqual(pairs[at-1],(ops['BG'],1))

    def test_speed_80_changes_are_blinds_timed_by_their_kind(self):
        events=[]
        def cmd(token,*args):
            events.append(dict(event=dict(op='control',token=token,arguments=[dict(value=v) for v in args])))
        def text():
            events.append(dict(event=dict(op='text',text='x',glyph_codes=[1],source_ready_cursor=dict(bank=1,address=0x8000+len(events),bit_buffer=1))))
        cmd(0x1031,57);text()
        cmd(0x102C,80,57);cmd(0x102B,80,248);text()
        cmd(0x102C,127,248);text()
        sil=dict(resources=[dict(sfc_id=n,allocation_slots=slots,steps=[dict(md_id=n,duration=2)]) for n,slots in [(57,3),(248,4)]])
        _, _, program, _, *_ = extract(dict(names={},events=events),dict(resources=[]),compile_port.OPS,compile_port.PUNCT,compile_port.key,sil)
        blind=compile_port.OPS['PORT_SIL_BLIND']
        pairs=list(zip(program[::2],program[1::2]))
        # A free starts two frames after its command; a load of four blocks once its graphics are in.
        self.assertEqual([arg for op,arg in pairs if op==blind],[2<<8|3, 32<<8|3])
        self.assertEqual(blind_arg(1)>>8, 9)
        first=pairs.index((blind,2<<8|3))
        self.assertEqual(pairs[first+1][0],compile_port.OPS['UNSILHOUETTE'])
        self.assertEqual(pairs[pairs.index((blind,32<<8|3))+1],(compile_port.OPS['SILHOUETTE'],248))

    def test_vignette_shows_the_picture_under_the_lens_until_effect_0(self):
        events=[]
        def cmd(token,*args):
            events.append(dict(event=dict(op='control',token=token,arguments=[dict(value=v) for v in args],source_ready_cursor=dict(bank=1,address=0x8000+len(events),bit_buffer=1))))
        def text():
            events.append(dict(event=dict(op='text',text='x',glyph_codes=[1],source_ready_cursor=dict(bank=1,address=0x8000+len(events),bit_buffer=1))))
        cmd(0x1028,122);cmd(0x103A,11);cmd(0x1027,122,5);text();cmd(0x1025)
        cmd(0x1028,122);cmd(0x103A,0);cmd(0x1027,122,5);text()
        backgrounds=dict(resources=[dict(sfc_id=5,md_id=0)],lenses=[dict(sfc_id=5,variant=1,md_id=0),dict(sfc_id=5,variant=0,md_id=0)])
        pages, deferred, program, _, *_ = extract(dict(names={},events=events),backgrounds,compile_port.OPS,compile_port.PUNCT,compile_port.key)
        self.assertEqual([p['scene']['bg'] for p in pages],[0,0])
        self.assertEqual([p['scene']['lens'] for p in pages],[2,0])
        pairs,ops=list(zip(program[::2],program[1::2])),compile_port.OPS
        self.assertEqual([arg for op,arg in pairs if op==ops['PORT_LENS']],[2])
        # The load (FADEIN, or people before it) comes after the lens.
        self.assertEqual(pairs[pairs.index((ops['PORT_LENS'],2))-1],(ops['BG'],0))
        self.assertEqual(deferred,[])

    def test_people_take_their_color_on_the_one_conversion_of_their_picture(self):
        events=[]
        def cmd(token,*args):
            events.append(dict(node='test',event=dict(op='control',token=token,arguments=[dict(value=v) for v in args],
                source_ready_cursor=dict(bank=1,address=0x8000+2*len(events),bit_buffer=1))))
        def text():
            events.append(dict(node='test',event=dict(op='text',text='x',glyph_codes=[1],
                source_ready_cursor=dict(bank=1,address=0x8000+2*len(events),bit_buffer=1))))
        cmd(0x1028,122);cmd(0x103E,6);cmd(0x103C,10);cmd(0x103D,10);cmd(0x1031,1);cmd(0x1027,122,5);text();cmd(0x1025)
        cmd(0x1028,122);cmd(0x1031,2);cmd(0x1027,122,5);text();cmd(0x1025)
        cmd(0x103C,31);cmd(0x103D,0);cmd(0x103E,31);cmd(0x1031,3);text();cmd(0x1025)
        cmd(0x1028,122);cmd(0x1027,122,5);text()
        sil=dict(resources=[dict(sfc_id=n,steps=[dict(md_id=n,duration=2)]) for n in (1,2,3)])
        backgrounds=dict(resources=[dict(sfc_id=5,md_id=0)])
        pages, deferred, program, _, *_ = extract(dict(names={},events=events),backgrounds,compile_port.OPS,compile_port.PUNCT,compile_port.key,sil)
        red,green,default=10<<10|10<<5|6,31<<10|31,0xFFFF
        self.assertEqual([p['scene']['sil_color'] for p in pages],[red,default,green,default])
        self.assertEqual({p['scene']['bg'] for p in pages},{0})
        pairs=list(zip(program[::2],program[1::2]))
        color=compile_port.OPS['PORT_SIL_COLOR']
        self.assertEqual([arg for op,arg in pairs if op==color],[red,default,green,default])
        self.assertLess(pairs.index((color,red)),next(i for i,(op,_) in enumerate(pairs) if op==compile_port.OPS['SILHOUETTE']))
        self.assertEqual(deferred,[])

    def test_a_page_clear_holds_what_follows_as_long_as_the_source(self):
        # The source's reader comes back from $1025 9 frames after the input when the clear waits
        # (the input, the page cursor down in 2, the clear in 7: counted from the input, bit 15).
        # A clear that does not wait ($103B 7 skips it) has no input to count from and is not held.
        def event(token, *args, at=0):
            return dict(node='fixture', event=dict(op='control', token=token,
                arguments=[dict(value=x) for x in args],
                source_ready_cursor=dict(bank=1,address=0x8000+at,bit_buffer=1)))
        def text(at):
            return dict(node='fixture',event=dict(op='text',text='x',glyph_codes=[1],
                source_ready_cursor=dict(bank=1,address=0x9000+at,bit_buffer=1)))
        route=dict(names={},events=[text(0),event(0x1025,at=1),text(2),event(0x103B,7,at=3),event(0x1025,at=4),text(5)])
        _, _, program, _, *_ = extract(route,dict(resources=[]),compile_port.OPS,compile_port.PUNCT,compile_port.key)
        clears=[arg for op,arg in zip(program[::2],program[1::2]) if op==compile_port.OPS['CLEAR']]
        self.assertEqual(clears,[0x8000|9,0])

    def test_finite_sound_marker_barrier_keeps_command_order(self):
        def event(token, *args):
            return dict(node='fixture', event=dict(op='control', token=token,
                arguments=[dict(value=x) for x in args],
                source_ready_cursor=dict(bank=1,address=0x8000+token,bit_buffer=1)))
        route=dict(names={},events=[event(0x1041,35),
            dict(node='fixture',event=dict(op='text',text='x',glyph_codes=[1],source_ready_cursor=dict(bank=1,address=0x9000,bit_buffer=1))),
            event(0x1046,35),event(0x1025)])
        audio=dict(bgm={},sfx=[dict(logical_id=35,md_id=0,loop=False,marker_min_frames=213,marker_frames=[])])
        _, deferred, program, _, *_ = extract(route,dict(resources=[]),compile_port.OPS,compile_port.PUNCT,compile_port.key,audio=audio)
        pairs=list(zip(program[::2],program[1::2]))
        self.assertLess(pairs.index((26,0)),pairs.index((31,0)))
        self.assertLess(pairs.index((31,0)),pairs.index((compile_port.OPS['CLEAR'],port_route.CLEAR_FROM_INPUT|port_route.CLEAR_WAIT_FRAMES)))
        self.assertEqual(deferred,[])
        audio['sfx'][0]['loop']=True
        _, pending, program, _, *_ = extract(route,dict(resources=[]),compile_port.OPS,compile_port.PUNCT,compile_port.key,audio=audio)
        self.assertEqual([e['token'] for e in pending],[0x1046])
        self.assertNotIn(31,program[::2])
        # Without what the source's read waits for - the frames to the marker, or to the sequence's
        # end - the port would wait only for its PCM, which is shorter: defer the command instead.
        audio['sfx'][0].update(loop=False,marker_min_frames=0,marker_frames=[])
        _, pending, program, _, *_ = extract(route,dict(resources=[]),compile_port.OPS,compile_port.PUNCT,compile_port.key,audio=audio)
        self.assertEqual([e['token'] for e in pending],[0x1046])
        self.assertNotIn(31,program[::2])

    def test_branch_runs_after_the_route_and_jumps_back_where_the_state_is_the_same(self):
        def item(op, address, **kw):
            return dict(node='fixture', event=dict(op=op, source_ready_cursor=dict(bank=1, address=address, bit_buffer=1), **kw))
        def control(address, token, *args):
            return item('control', address, token=token, arguments=[dict(value=x) for x in args])
        preview = [dict(op='text', text='o', glyph_codes=[9])]
        choice = item('choice', 0x9000, token=0x1054, selected_option=0,
                      options=[dict(option_index=i, preview=preview) for i in range(2)])
        # The route's option shows its text on the picture it fades to; the page goes on at the merge.
        events = [choice, control(0x9100, 0x1028, 122), control(0x9102, 0x1027, 122, 1),
                  item('text', 0x9104, text='m', glyph_codes=[1]), control(0x9106, 0x1058),
                  item('text', 0x9200, text='x', glyph_codes=[2]), control(0x9202, 0x1058), control(0x9204, 0x1025),
                  item('text', 0x9206, text='y', glyph_codes=[3]), control(0x9208, 0x1025)]
        branch = [control(0xA000, 0x1028, 122), control(0xA002, 0x1027, 122, 2),
                  item('text', 0xA004, text='b', glyph_codes=[4]), control(0xA006, 0x1025),
                  control(0xA008, 0x1028, 122), control(0xA00A, 0x1027, 122, 1)]
        route = dict(names={}, events=events, branches=[dict(
            choice=dict(node='fixture', cursor=[1, 0x9000, 1], index=0), option=1, events=branch,
            merge=dict(node='fixture', index=5))])
        backgrounds = dict(resources=[dict(sfc_id=i, md_id=i) for i in range(3)])
        pages, _, program, pcs, *_ = extract(route, backgrounds, compile_port.OPS, compile_port.PUNCT, compile_port.key)
        ops = {v: k for k, v in compile_port.OPS.items()}
        pairs = [(ops[op], arg) for op, arg in zip(program[::2], program[1::2])]
        self.assertEqual(pages[0]['choice_movable'], [0, 1])
        at = pairs.index(('PORT_CHOICE', 0))
        self.assertEqual(pairs[at + 1:at + 4], [('CLEAR', 0), ('PORT_ON_CHOICE', 1), ('GOTO', 2 * pairs.index(('END', 0)) + 2)])
        # The branch shows its page, then the merge's text on a page of its own, and goes back into
        # the route at the page after, where both ways have the same picture and an empty page.
        keys = [p['key'][2] for p in pages]
        self.assertEqual(keys, [0x9000, 0x9104, 0x9206, 0xA004, 0x9200])
        self.assertEqual(pages[4]['text'], 'x。' + '\x10')
        back = pairs[-1]
        self.assertEqual(back[0], 'GOTO')
        self.assertEqual(pairs[back[1] // 2], ('TEXT', 2))
        branch_bgs = [arg for op, arg in pairs[pairs.index(('END', 0)):] if op == 'BG']
        self.assertEqual(branch_bgs, [2, 1])
        self.assertEqual(pcs[3], 2 * pairs.index(('TEXT', 3)))

    def test_a_choice_two_ways_walk_is_compiled_once_per_state(self):
        """A branch's code goes on from the state at its choice, so each state gets its own copy.

        Two ways leave the route and reach the same inner choice with pictures of their own. Its
        other option is a branch, which both ways have to offer: one copy of its code per state
        (2026-12-07; before, the build stopped at the second way through such a choice, which is
        what the choices inside the stabbing route's ways meet).
        """
        def item(op, address, **kw):
            return dict(node='fixture', event=dict(op=op, source_ready_cursor=dict(bank=1, address=address,
                                                                                   bit_buffer=1), **kw))
        def control(address, token, *args):
            return item('control', address, token=token, arguments=[dict(value=x) for x in args])
        preview = [dict(op='text', text='o', glyph_codes=[9])]
        def choice(address, options):
            return item('choice', address, token=0x1054, selected_option=0,
                        options=[dict(option_index=i, preview=preview) for i in range(options)])
        events = [choice(0x9000, 3), control(0x9100, 0x1028, 122), control(0x9102, 0x1027, 122, 1),
                  item('text', 0x9104, text='m', glyph_codes=[1]), control(0x9106, 0x1025),
                  item('text', 0x9108, text='y', glyph_codes=[2]), control(0x910A, 0x1025)]
        def way(base, picture):
            """A way that shows a picture of its own and then walks the inner choice, which is the
            same source events for both ways - what differs when they reach it is the picture."""
            return [control(base, 0x1028, 122), control(base + 2, 0x1027, 122, picture),
                    choice(0xA100, 2), item('text', 0xA102, text='b', glyph_codes=[3]),
                    control(0xA104, 0x1025), control(0xA106, 0x1028, 122), control(0xA108, 0x1027, 122, 1)]
        inner = [item('text', 0xC000, text='z', glyph_codes=[4]), control(0xC002, 0x1025),
                 control(0xC004, 0x1028, 122), control(0xC006, 0x1027, 122, 1)]
        merge = dict(node='fixture', index=5)
        route = dict(names={}, events=events, branches=[
            dict(choice=dict(node='fixture', cursor=[1, 0x9000, 1], index=0), option=1,
                 events=way(0xA000, 2), merge=merge, parent=None),
            dict(choice=dict(node='fixture', cursor=[1, 0x9000, 1], index=0), option=2,
                 events=way(0xB000, 3), merge=merge, parent=None),
            dict(choice=dict(node='fixture', cursor=[1, 0xA100, 1], index=2), option=1,
                 events=inner, merge=merge, parent=0)])
        backgrounds = dict(resources=[dict(sfc_id=i, md_id=i) for i in range(4)])
        pages, _, program, *_ = extract(route, backgrounds, compile_port.OPS, compile_port.PUNCT,
                                        compile_port.key)
        ops = {v: k for k, v in compile_port.OPS.items()}
        pairs = [(ops[op], arg) for op, arg in zip(program[::2], program[1::2])]
        # The inner choice is on two pages, one per picture, and both let the cursor move.
        inner_pages = [n for n, page in enumerate(pages) if page['key'][1:] == [1, 0xA100, 1]]
        self.assertEqual(len(inner_pages), 2)
        self.assertEqual([pages[n]['scene']['bg'] for n in inner_pages], [2, 3])
        self.assertEqual([pages[n]['choice_movable'] for n in inner_pages], [[0, 1], [0, 1]])
        # Each of the two offers the option right after its page, and they jump to code of their own.
        targets = []
        for page in inner_pages:
            at = pairs.index(('PORT_CHOICE', page))
            self.assertEqual(pairs[at + 1:at + 3], [('CLEAR', 0), ('PORT_ON_CHOICE', 1)])
            self.assertEqual(pairs[at + 3][0], 'GOTO')
            targets.append(pairs[at + 3][1])
        self.assertEqual(len(set(targets)), 2)
        # Each copy's code begins by showing the branch's text, on a page of its own: the picture
        # it is read on is the one the way came with.
        self.assertEqual([pairs[target // 2][0] for target in targets], ['TEXT', 'TEXT'])
        own = [page for page in pages if page['text'].startswith('z')]
        self.assertEqual([page['scene']['bg'] for page in own], [2, 3])

    def test_a_way_that_ended_the_lens_merges_with_one_that_did_not(self):
        """$103A 0 after a lens is only the end of that lens for its own event ($0B/$37 on, $00 off).

        The route turns the flashback lens on and off between the choice and the merge; the branch
        passes neither. Both reach the merge with no lens, so the branch must take the route's code.
        """
        def item(op, address, **kw):
            return dict(node='fixture', event=dict(op=op, source_ready_cursor=dict(bank=1, address=address, bit_buffer=1), **kw))
        def control(address, token, *args):
            return item('control', address, token=token, arguments=[dict(value=x) for x in args])
        preview = [dict(op='text', text='o', glyph_codes=[9])]
        choice = item('choice', 0x9000, token=0x1054, selected_option=0,
                      options=[dict(option_index=i, preview=preview) for i in range(2)])
        events = [choice, control(0x9010, 0x103A, 11), control(0x9012, 0x103A, 0),
                  control(0x9100, 0x1028, 122), control(0x9102, 0x1027, 122, 1),
                  item('text', 0x9104, text='m', glyph_codes=[1]), control(0x9106, 0x1058),
                  item('text', 0x9200, text='x', glyph_codes=[2]), control(0x9202, 0x1058), control(0x9204, 0x1025),
                  item('text', 0x9206, text='y', glyph_codes=[3]), control(0x9208, 0x1025)]
        branch = [control(0xA000, 0x1028, 122), control(0xA002, 0x1027, 122, 2),
                  item('text', 0xA004, text='b', glyph_codes=[4]), control(0xA006, 0x1025),
                  control(0xA008, 0x1028, 122), control(0xA00A, 0x1027, 122, 1)]
        route = dict(names={}, events=events, branches=[dict(
            choice=dict(node='fixture', cursor=[1, 0x9000, 1], index=0), option=1, events=branch,
            merge=dict(node='fixture', index=7))])
        backgrounds = dict(resources=[dict(sfc_id=i, md_id=i) for i in range(3)])
        _, _, program, *_ = extract(route, backgrounds, compile_port.OPS, compile_port.PUNCT, compile_port.key)
        ops = {v: k for k, v in compile_port.OPS.items()}
        pairs = [(ops[op], arg) for op, arg in zip(program[::2], program[1::2])]
        back = pairs[-1]
        self.assertEqual(back[0], 'GOTO')                       # the branch goes back into the route
        self.assertLess(back[1] // 2, pairs.index(('END', 0)))

    def test_the_rom_holds_a_program_counter_as_an_instruction_number(self):
        """A pc counts instructions - two words - so one word of argument reaches the whole program.

        The compiler works in words; `by_instruction` is where they turn, on the way into the ROM,
        and the runtime shifts them back (main.c: NVL_OP_GOTO, portBoot). A word that is no
        instruction stops the build instead of becoming a jump into the middle of one.
        """
        program = [compile_port.OPS['TEXT'], 0, compile_port.OPS['GOTO'], 0,
                   compile_port.OPS['TEXT'], 1, compile_port.OPS['END'], 0]
        self.assertEqual(port_route.by_instruction(program, compile_port.OPS)[3], 0)
        program[3] = 4
        self.assertEqual(port_route.by_instruction(program, compile_port.OPS)[3], 2)
        self.assertEqual(port_route.instruction_of(len(program), program), len(program) // 2)
        for bad in (3, len(program) + 2):
            program[3] = bad
            with self.assertRaises(ValueError):
                port_route.by_instruction(program, compile_port.OPS)

    def test_nested_branches_rejoin_the_code_of_an_earlier_branch(self):
        def item(node, op, address, **kw):
            return dict(node=node, event_index=address & 0xFF, event=dict(op=op, source_ready_cursor=dict(bank=1, address=address, bit_buffer=1), **kw))
        def control(node, address, token, *args):
            return item(node, 'control', address, token=token, arguments=[dict(value=x) for x in args])
        def choice(node, address, count, selected):
            preview = [dict(op='text', text='o', glyph_codes=[9])]
            return item(node, 'choice', address, token=0x1054, selected_option=selected,
                        options=[dict(option_index=i, preview=preview) for i in range(count)])
        # The route's option 0, then the merge node M. Options 1 (A) and 2 (C) both pass the shared node S;
        # C has a choice of its own whose option 1 also goes on to S.
        shared = [control('S', 0x9301, 0x1025), item('S', 'text', 0x9302, text='s', glyph_codes=[5]),
                  control('S', 0x9303, 0x1025)]
        events = [choice('R', 0x9000, 3, 0), item('R', 'text', 0x9001, text='r', glyph_codes=[1]),
                  control('M', 0x9100, 0x1025), item('M', 'text', 0x9101, text='m', glyph_codes=[2]),
                  control('M', 0x9102, 0x1025)]
        a = [item('A', 'text', 0xA001, text='a', glyph_codes=[3])] + shared
        c = [choice('C', 0xC000, 2, 0), item('C', 'text', 0xC001, text='c', glyph_codes=[4])] + shared
        c1 = [item('D', 'text', 0xD001, text='d', glyph_codes=[6])] + shared
        merge = dict(node='M', index=2)
        route = dict(names={}, events=events, branches=[
            dict(choice=dict(node='R', cursor=[1, 0x9000, 1], index=0), option=1, events=a, merge=merge, parent=None),
            dict(choice=dict(node='R', cursor=[1, 0x9000, 1], index=0), option=2, events=c, merge=merge, parent=None),
            dict(choice=dict(node='C', cursor=[1, 0xC000, 1], index=0), option=1, events=c1, merge=merge, parent=1)])
        pages, _, program, _, *_ = extract(route, dict(resources=[dict(sfc_id=1, md_id=0)]), compile_port.OPS,
                                          compile_port.PUNCT, compile_port.key)
        ops = {v: k for k, v in compile_port.OPS.items()}
        pairs = [(ops[op], arg) for op, arg in zip(program[::2], program[1::2])]
        keys = [p['key'][2] for p in pages]
        # The shared page is compiled once (by A); C and C's option 1 jump into A's code for it.
        self.assertEqual(keys.count(0x9302), 1)
        self.assertEqual([p.get('choice_movable') for p in pages if 'choice_options' in p], [[0, 1, 2], [0, 1]])
        at = pairs.index(('TEXT', keys.index(0x9302)))
        jumps_into_shared = [i for i, (op, arg) in enumerate(pairs) if op == 'GOTO' and i > at and at - 2 <= arg // 2 <= at]
        self.assertEqual(len(jumps_into_shared), 2)
        self.assertEqual([op for op, _ in pairs].count('PORT_ON_CHOICE'), 3)

    def test_branch_pages_with_another_scene_resume_in_the_branch(self):
        def item(op, address, **kw):
            return dict(node='fixture', event=dict(op=op, source_ready_cursor=dict(bank=1, address=address, bit_buffer=1), **kw))
        def control(address, token, *args):
            return item('control', address, token=token, arguments=[dict(value=x) for x in args])
        choice = item('choice', 0x9000, token=0x1054, selected_option=0,
                      options=[dict(option_index=i, preview=[dict(op='text', text='o', glyph_codes=[9])]) for i in range(2)])
        # The route and the branch reach the merge with different people on the same picture.
        events = [choice, control(0x9100, 0x1031, 2), control(0x9200, 0x1025),
                  item('text', 0x9202, text='m', glyph_codes=[1]), control(0x9204, 0x1025),
                  control(0x9206, 0x1028, 122), control(0x9208, 0x1027, 122, 1),
                  item('text', 0x920A, text='z', glyph_codes=[2]), control(0x920C, 0x1025)]
        route = dict(names={}, events=events, branches=[dict(
            choice=dict(node='fixture', cursor=[1, 0x9000, 1], index=0), option=1, events=[control(0xA000, 0x1031, 3)],
            merge=dict(node='fixture', index=2))])
        people = dict(resources=[dict(sfc_id=i, steps=[dict(md_id=i + 10)]) for i in (2, 3)])
        pages, _, program, pcs, *_ = extract(route, dict(resources=[dict(sfc_id=1, md_id=0)]), compile_port.OPS,
                                            compile_port.PUNCT, compile_port.key, people)
        end = 2 * program[::2].index(compile_port.OPS['END'])
        shown = [(p, pc) for p, pc in zip(pages, pcs) if p['key'][2] == 0x9202]
        self.assertEqual([p['scene']['silhouettes'] for p, _ in shown], [[12], [13]])
        self.assertEqual(shown[0][0]['key'][0], 1)        # the route's key does not change
        self.assertNotEqual(shown[1][0]['key'][0], 1)
        self.assertLess(shown[0][1], end)
        self.assertGreater(shown[1][1], end)              # and the branch's goes on in the branch
        self.assertEqual([p['key'][2] for p in pages].count(0x920A), 1)

    def test_branch_with_its_own_ending_and_chapter(self):
        def item(node, op, address, **kw):
            return dict(node=node, event=dict(op=op, source_ready_cursor=dict(bank=1, address=address, bit_buffer=1), **kw))
        def control(node, address, token, *args):
            return item(node, 'control', address, token=token, arguments=[dict(value=x) for x in args])
        def chapter(node, address, code):
            return [control(node, address, 0x1024), item(node, 'text', address + 1, text='t', glyph_codes=[code]),
                    control(node, address + 2, 0x1025)]
        choice = item('R', 'choice', 0x9000, token=0x1054, selected_option=0,
                      options=[dict(option_index=i, preview=[dict(op='text', text='o', glyph_codes=[9])]) for i in range(2)])
        events = chapter('R', 0x8000, 1) + [choice] + chapter('R', 0x9100, 2) + [
            item('R', 'text', 0x9200, text='r', glyph_codes=[3]), control('R', 0x9201, 0x1025)]
        own = chapter('B', 0xA000, 4) + [item('B', 'text', 0xA100, text='b', glyph_codes=[5]),
                                        control('B', 0xA101, 0x103B, 36), control('B', 0xA102, 0x1018)]
        route = dict(names={}, events=events, branches=[dict(
            choice=dict(node='R', cursor=[1, 0x9000, 1], index=3), option=1, events=own, merge=None, parent=None)])
        pages, _, program, _, chapters, *_ = extract(route, dict(resources=[dict(sfc_id=1, md_id=0)]),
                                                     compile_port.OPS, compile_port.PUNCT, compile_port.key)
        self.assertEqual(chapters, [[[1]], [[2]], [[4]]])
        shown = {p['key'][2]: p['scene'] for p in pages}
        self.assertEqual((shown[0x9200]['chapter'], shown[0xA100]['chapter']), (2, 3))
        # The bookmark's number is the chapter's place on its own way, not its place in the titles.
        self.assertEqual((shown[0x9200]['chapter_number'], shown[0xA100]['chapter_number']), (2, 2))
        self.assertEqual(program[-2], compile_port.OPS['END'])
        self.assertEqual(program[::2].count(compile_port.OPS['END']), 2)


class TelevisionStatic(unittest.TestCase):
    """Picture effect $0F is the static between the television's channels ($0D:B32C, the way of
    ending 20): it comes up where the picture was and runs until $103A 0 cancels it."""
    def events(self):
        events = []
        def add(token, *values, text=None):
            cursor = dict(bank=13, address=0xB300 + len(events), bit_buffer=1)
            if text is not None:
                events.append(dict(node='fixture', event=dict(op='text', source_ready_cursor=cursor,
                                                              text=text, glyph_codes=[1])))
                return
            events.append(dict(node='fixture', event=dict(op='control', token=token, source_ready_cursor=cursor,
                                                          arguments=[dict(value=v) for v in values])))
        add(0x1027, 127, 2)                    # the picture with the television
        add(None, text='x')
        add(0x1025)                            # a page under it
        add(0x103A, 0x2F)                      # the television goes off
        add(0x103A, 0x0F)                      # the static
        add(None, text='y')
        add(0x1025)                            # a page under the static
        add(0x103A, 0)                         # cancelled
        add(0x1027, 127, 2)                    # the next channel
        add(None, text='z')
        add(0x1025)
        return events

    def test_the_static_starts_and_is_cancelled(self):
        pages, _, program, _, *_ = extract(dict(names={}, events=self.events()),
            dict(resources=[dict(sfc_id=1, md_id=0), dict(sfc_id=2, md_id=1)]), compile_port.OPS,
            compile_port.PUNCT, compile_port.key)
        ops = {v: k for k, v in compile_port.OPS.items()}
        emitted = [(ops[op], arg) for op, arg in zip(program[::2], program[1::2])
                   if ops[op] in ('PORT_TV_OFF', 'PORT_STATIC')]
        self.assertEqual(emitted, [('PORT_TV_OFF', 0), ('PORT_STATIC', 1), ('PORT_STATIC', 0)])
        # The source's save holds the scene, not the effect: the page under the static resumes
        # with the picture, neither on a black screen (bit0) nor on the casing alone (bit4).
        screens = [p['scene']['black'] | p['scene']['alone'] * 16 for p in pages]
        self.assertEqual(screens, [0, 0, 0])


class OpHandlers(unittest.TestCase):
    """Every op the compiler can emit needs code in the engine (compile_port.check_op_handlers).

    The interpreter sends what it does not handle itself to execAsyncOp, so a new op only needs its
    case there; an op with no case anywhere would run and do nothing. PORT_OVERLAY, PORT_TV_OFF and
    PORT_STATIC were dropped that way until 2026-12-04."""
    SRC = Path(__file__).resolve().parents[1] / 'targets/md/engine/src'

    def test_every_op_has_a_case(self):
        compile_port.check_op_handlers(self.SRC)

    def test_an_op_without_a_case_stops_the_build(self):
        ops = dict(compile_port.OPS)
        try:
            compile_port.OPS['PORT_NO_CODE'] = max(ops.values()) + 1
            with self.assertRaises(ValueError) as caught:
                compile_port.check_op_handlers(self.SRC)
        finally:
            compile_port.OPS.clear(); compile_port.OPS.update(ops)
        self.assertIn('PORT_NO_CODE', str(caught.exception))


class SlitAndStutter(unittest.TestCase):
    """The two effects the epilogue's ways brought: $2D's slit and $35's stutter."""

    def route(self, *effects, overlay=None):
        events = []
        for i, effect in enumerate(effects):
            cursor = dict(bank=6, address=0x8100 + 8 * i, bit_buffer=1)
            events.append(dict(node='fixture', event=dict(op='control', token=0x103A,
                                                          source_ready_cursor=cursor,
                                                          arguments=[dict(value=effect)])))
        cursor = dict(bank=6, address=0x8200, bit_buffer=1)
        if overlay is not None:
            events.append(dict(node='fixture', event=dict(op='control', token=0x1037, source_ready_cursor=cursor,
                                                          arguments=[dict(value=overlay)])))
        events.append(dict(node='fixture', event=dict(op='control', token=0x1027, source_ready_cursor=cursor,
                                                      arguments=[dict(value=1), dict(value=1)])))
        events.append(dict(node='fixture', event=dict(op='text', source_ready_cursor=dict(bank=6, address=0x8210, bit_buffer=1),
                                                      text='x', glyph_codes=[1])))
        return dict(names={}, events=events)

    def compile_(self, *effects, overlay=None, overlays=()):
        backgrounds = dict(resources=[dict(sfc_id=1, md_id=0)], shake=None, snow_winds=None,
                           overlays=[dict(picture=1, overlay=one, md_id=i) for i, one in enumerate(overlays)])
        return extract(self.route(*effects, overlay=overlay), backgrounds, compile_port.OPS,
                       compile_port.PUNCT, compile_port.key)

    def slit(self, program):
        return [arg for op, arg in zip(program[::2], program[1::2]) if op == compile_port.OPS['PORT_SLIT']]

    def test_the_open_takes_the_dots_the_command_names(self):
        # $17 opens the next picture eight dots a frame, $2D three ($03:B112 enters the same routine
        # with its own count), and the runtime reads them from PORT_SLIT's own argument.
        for effect, dots in ((port_route.SLIT_OPEN, 8), (port_route.SLIT_OPEN_SLOW, 3)):
            _, _, program, *_ = self.compile_(effect)
            self.assertEqual([port_route.SLIT_OPENS | dots << 8 | port_route.SLIT_OPEN_DELAY],
                             self.slit(program))

    def test_the_stutter_runs_its_own_frames_and_ends_with_the_overlay(self):
        # $35 stutters for 21 frames and its tail leaves BG2 on, so the page carries no blink to
        # cancel and the overlay is what the resume of that page has to put back.
        pages, _, program, *_ = self.compile_(port_route.BLINK_ONCE)
        pairs = list(zip(program[::2], program[1::2]))
        blinks = [arg for op, arg in pairs if op == compile_port.OPS['PORT_BLINK']]
        self.assertEqual([port_route.BLINK_ONCE_FRAMES << 8 | port_route.BLINK_ONCE_MASK], blinks)
        # Its loop waits a frame a pass, so the page is held for them whether or not BG2 holds a pair.
        self.assertIn((compile_port.OPS['WAIT'], port_route.BLINK_ONCE_FRAMES), pairs)
        self.assertEqual([0], [page['scene']['blink'] for page in pages])
        self.assertEqual([1], [page['scene']['overlay'] for page in pages])


class FadedSoundWithAMarker(unittest.TestCase):
    """$1046 on a sound the way has just faded, whose sequence raises a marker of its own."""

    def compile_(self, entry, rate=20):
        events = []
        for i, (token, args) in enumerate([(0x1041, [31]), (0x1044, [rate, 31]), (0x1046, [31])]):
            events.append(dict(node='fixture', event=dict(op='control', token=token,
                arguments=[dict(value=a) for a in args],
                source_ready_cursor=dict(bank=1, address=0x8000 + i, bit_buffer=1))))
        audio = dict(bgm={}, sfx=[dict({'logical_id': 31, 'md_id': 0, 'loop': True, 'tempo': 90,
                                        'marker_min_frames': 0, 'marker_frames': []}, **entry)])
        return extract(dict(names={}, events=events), dict(resources=[dict(sfc_id=1, md_id=0)]),
                       compile_port.OPS, compile_port.PUNCT, compile_port.key, audio=audio)

    def test_the_fade_ends_the_wait_where_no_marker_comes_before_it(self):
        # The measurement looked 719 frames and the sequence answered nothing, so the fade (171
        # frames at rate 20, tempo 90) is what the source's read waits for - as for a sequence that
        # raises no marker at all. The sound loops, so there is no end of its own to wait for.
        _, deferred, program, *_ = self.compile_(dict(markerless=False, marker_limit=719))
        pairs = list(zip(program[::2], program[1::2]))
        self.assertIn((compile_port.OPS['WAIT'], 171), pairs)
        self.assertEqual([], [d['token'] for d in deferred])

    def test_a_marker_before_the_fade_is_the_end_instead(self):
        _, _, program, *_ = self.compile_(dict(markerless=False, marker_limit=719, marker_frames=[90]))
        self.assertIn((compile_port.OPS['WAIT'], 90), list(zip(program[::2], program[1::2])))

    def test_a_marker_the_measurement_did_not_reach_stops_the_build(self):
        # Looked at for less than the fade lasts: the marker could be the earlier end, and the
        # entry has to say so rather than the wait being guessed.
        with self.assertRaisesRegex(ValueError, 'did not reach'):
            self.compile_(dict(markerless=False, marker_limit=60))

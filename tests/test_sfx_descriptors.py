import json
from pathlib import Path
import sys
import tempfile
import unittest
import wave

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'converter/common'), str(Path(__file__).resolve().parents[1] / 'converter/md')]
from render_route_sfx import sound_descriptor
from build_route_sfx import build

class DescriptorTests(unittest.TestCase):
    def test_descriptor_separates_control_from_tracking_flag(self):
        rom=bytearray(0xC000)
        rom[0xBBCB+88*2:0xBBCD+88*2]=(0x8453).to_bytes(2,'little')
        self.assertEqual(sound_descriptor(rom,88),(83,4))
        rom[0xBBCB+88*2+1]&=127
        self.assertEqual(sound_descriptor(rom,88),(83,4))

    def fixture(self,root,wrong=False):
        rom=bytearray(0xC000)
        for logical,control in ((1,2),(2,4)):
            rom[0xBBCB+logical*2:0xBBCD+logical*2]=(3|(control<<8)).to_bytes(2,'little')
        (root/'original.smc').write_bytes(rom)
        catalog=root/'docs/scenario/disasm/audio_catalog_v000.json';catalog.parent.mkdir(parents=True)
        wav=root/'out/audio';wav.mkdir(parents=True)
        records=[]
        for logical,control in ((1,2),(2,4)):
            with wave.open(str(wav/f'{logical}.wav'),'wb') as source:
                source.setparams((2,2,32000,0,'NONE','not compressed'))
                source.writeframes(logical.to_bytes(2,'little')*640)
            records.append(dict(sequence_record_id=3,initial_control_id=0 if wrong else control,
                playback_class='quick_one_shot',rendered_wav=dict(path=f'{logical}.wav'),
                logical_sound_aliases=[dict(logical_id=f'${logical:02X}')]))
        catalog.write_text(json.dumps(dict(records=records)))
        route=root/'route.json';route.write_text(json.dumps(dict(events=[
            dict(event=dict(token=0x1041,arguments=[dict(value=x)])) for x in (1,2)])))
        music=root/'music.json';music.write_text(json.dumps(dict(bgm={})))
        return route,music

    def test_same_sequence_different_controls_are_not_deduplicated(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);route,music=self.fixture(root)
            build(route,music,root,root/'converted',menu={})
            entries=json.loads((root/'converted/audio.json').read_text())['sfx']
            self.assertEqual([x['initial_control_id'] for x in entries],[2,4])
            self.assertEqual(len({x['file'] for x in entries}),2)
            self.assertTrue(all(x['bytes']==256 for x in entries))

    def test_sequence_only_catalog_cannot_silently_drop_control(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);route,music=self.fixture(root,wrong=True)
            with self.assertRaisesRegex(ValueError,'initial control was not rendered'):
                build(route,music,root,root/'converted',menu={})

    def test_sustained_recording_uses_its_explicit_loop_window(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            route, music = self.fixture(root)
            catalog = root / 'docs/scenario/disasm/audio_catalog_v000.json'
            data = json.loads(catalog.read_text())
            record = data['records'][0]
            record['playback_class'] = 'sustained'
            record['rendered_wav']['loop_window'] = {'start_frame': 10, 'end_frame': 250}
            catalog.write_text(json.dumps(data))
            build(route, music, root, root/'converted', menu={})
            pcm = json.loads((root/'converted/audio.json').read_text())['sfx'][0]
            self.assertTrue(pcm['loop'])
            self.assertEqual(pcm['loop_window']['end_frame'], 250)
            self.assertEqual(pcm['bytes'] % 256, 0)

    def test_menu_sounds_are_built_without_the_route_and_named(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            route, music = self.fixture(root)
            route.write_text(json.dumps(dict(events=[dict(event=dict(token=0x1041, arguments=[dict(value=1)]))])))
            build(route, music, root, root/'converted', menu={2: 'bookmark_switch'})
            audio = json.loads((root/'converted/audio.json').read_text())
            self.assertEqual([x['logical_id'] for x in audio['sfx']], [1, 2])
            self.assertEqual(audio['menu_sfx'], {'bookmark_switch': 1})

if __name__=='__main__':unittest.main()

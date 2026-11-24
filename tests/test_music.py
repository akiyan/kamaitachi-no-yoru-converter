"""LHA reader and music preparation checks with synthetic archives (no network)."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/md'), str(ROOT / 'tests')]
import lha  # noqa: E402
import midi_start  # noqa: E402
import prepare_music  # noqa: E402
from test_spc_render import drum_rom  # noqa: E402


def stored_archive(members):
    """Build a level-1 LHA archive with uncompressed (-lh0-) members."""
    out = bytearray()
    for name, data in members:
        encoded = name.encode('cp932')
        body = (b'-lh0-' + len(data).to_bytes(4, 'little') + len(data).to_bytes(4, 'little')
                + bytes(4) + bytes([0x20, 1, len(encoded)]) + encoded
                + lha.crc16(data).to_bytes(2, 'little') + b'U' + bytes(2))
        out += bytes([len(body), sum(body) & 0xFF]) + body + data
    return bytes(out + b'\0')


MIDI = b'MThd\0\0\0\x06\0\0\0\x01\0\x60MTrk\0\0\0\x04\0\xff\x2f\0'


class Lha(unittest.TestCase):
    def test_stored_members_and_crc(self):
        archive = stored_archive([('readme.txt', b'notes'), ('song.mid', MIDI)])
        self.assertEqual(lha.extract_bytes(archive), {'readme.txt': b'notes', 'song.mid': MIDI})
        broken = bytearray(archive)
        broken[-3] ^= 1
        with self.assertRaisesRegex(ValueError, 'CRC'):
            lha.extract_bytes(bytes(broken))


class PrepareMusic(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.cache = root / 'cache'
        self.cache.mkdir()
        archive = stored_archive([('kama-song.mid', MIDI)])
        (self.cache / 'kama-song.lzh').write_bytes(archive)
        self.converter = root / 'genvgm.py'
        self.converter.write_text('import sys\nopen(sys.argv[2], "wb").write(b"Vgm " + bytes(60))\n'
                                  'open(sys.argv[2] + ".args", "w").write("\\n".join(sys.argv[3:]))\n')
        self.mapping = root / 'mapping.json'
        self.table = dict(source=dict(url='https://example.invalid/'),
                          converter=dict(repository='https://example.invalid/midi2vgm', revision='0' * 40,
                                         flags=['--pcm-drums', '--atten=6']),
                          songs={'7': dict(title='Song', archive='https://example.invalid/kama-song.lzh',
                                           archive_sha256=hashlib.sha256(archive).hexdigest(),
                                           member='kama-song.mid', midi_sha256=hashlib.sha256(MIDI).hexdigest())})
        self.mapping.write_text(json.dumps(self.table))
        self.output = root / 'music'

    def tearDown(self):
        self.temp.cleanup()

    def test_verified_archive_is_converted(self):
        manifest = prepare_music.prepare(self.output, self.converter, self.mapping, self.cache)
        track = manifest['tracks'][0]
        self.assertEqual(track['id'], '07')
        self.assertEqual((self.output / '07.mid').read_bytes(), MIDI)
        self.assertEqual(track['vgm_sha256'], hashlib.sha256((self.output / '07.vgm').read_bytes()).hexdigest())
        self.assertEqual(json.loads((self.output / 'manifest.json').read_text())['tracks'][0]['flags'],
                         ['--pcm-drums', '--atten=6'])

    def test_changed_archive_is_rejected(self):
        self.table['songs']['7']['archive_sha256'] = '0' * 64
        self.mapping.write_text(json.dumps(self.table))
        with self.assertRaisesRegex(ValueError, 'Archive changed'):
            prepare_music.prepare(self.output, self.converter, self.mapping, self.cache)

    def test_a_selection_is_the_mapped_song_from_its_tick(self):
        track = bytes([0, 0xC0, 5, 0, 0x90, 60, 80, 0x60, 60, 0, 0, 62, 80, 0x60, 62, 0, 0, 0xFF, 0x2F, 0])
        midi = MIDI[:14] + b'MTrk' + len(track).to_bytes(4, 'big') + track
        archive = stored_archive([('kama-song.mid', midi)])
        (self.cache / 'kama-song.lzh').write_bytes(archive)
        song = self.table['songs']['7']
        song.update(archive_sha256=hashlib.sha256(archive).hexdigest(), midi_sha256=hashlib.sha256(midi).hexdigest())
        wanted = midi_start.start_at(midi, 0x60)
        self.assertEqual(wanted[22:], bytes([0, 0xC0, 5, 0, 0x90, 62, 80, 0x60, 0x90, 62, 0, 0, 0xFF, 0x2F, 0]))
        selection = dict(song, logical=7, control=1, song=107, start_tick=0x60, edited_sha256=hashlib.sha256(wanted).hexdigest())
        self.table['selections'] = [selection]
        self.mapping.write_text(json.dumps(self.table))
        tracks = prepare_music.prepare(self.output, self.converter, self.mapping, self.cache)['tracks']
        self.assertEqual([t['id'] for t in tracks], ['07', '107'])
        self.assertEqual((self.output / '107.mid').read_bytes(), wanted)
        self.assertEqual((self.output / '07.mid').read_bytes(), midi)
        selection['edited_sha256'] = '0' * 64
        self.mapping.write_text(json.dumps(self.table))
        with self.assertRaisesRegex(ValueError, 'Unexpected result'):
            prepare_music.prepare(self.output, self.converter, self.mapping, self.cache)
        with self.assertRaisesRegex(ValueError, 'No note'):
            midi_start.start_at(midi, 0x200)

    def test_the_parts_of_a_song_in_parts_are_prepared_too(self):
        song = self.table['songs']['7']
        section = dict(logical=7, control=1, first_seconds=1.0, period_seconds=2.0,
                       intro=dict(song, song=142), theme=dict(song, song=143))
        self.table['sections'] = [section]
        self.assertEqual([s['song'] for s in prepare_music.extra_songs(self.table)], [142, 143])
        self.mapping.write_text(json.dumps(self.table))
        tracks = prepare_music.prepare(self.output, self.converter, self.mapping, self.cache)['tracks']
        self.assertEqual([t['id'] for t in tracks], ['07', '142', '143'])

    def jingle(self, edits, edited):
        song = dict(self.table['songs']['7'], song=203, flags=['--no-bass', '--no-loop'], edits=edits,
                    edited_sha256=hashlib.sha256(edited).hexdigest())
        self.table['jingles'] = {'58': song}
        self.mapping.write_text(json.dumps(self.table))

    def test_jingle_is_edited_and_converted_with_its_own_flags(self):
        fixed = bytearray(MIDI)
        fixed[13] = 0x78
        self.jingle([{'offset': 13, 'from': 0x60, 'to': 0x78}], fixed)
        manifest = prepare_music.prepare(self.output, self.converter, self.mapping, self.cache)
        song, jingle = manifest['tracks']
        self.assertEqual(((self.output / '07.mid').read_bytes(), song['flags']), (MIDI, ['--pcm-drums', '--atten=6']))
        self.assertEqual((jingle['id'], (self.output / '203.mid').read_bytes()), ('203', bytes(fixed)))
        self.assertEqual(jingle['flags'], ['--pcm-drums', '--atten=6', '--no-bass', '--no-loop'])
        self.assertEqual((self.output / '203.vgm.args').read_text().splitlines(), jingle['flags'])
        self.assertEqual(jingle['edited_sha256'], hashlib.sha256(fixed).hexdigest())

    def test_misplaced_edit_and_duplicate_song_are_rejected(self):
        self.jingle([{'offset': 12, 'from': 0x60, 'to': 0x78}], MIDI)
        with self.assertRaisesRegex(ValueError, 'does not fit'):
            prepare_music.prepare(self.output, self.converter, self.mapping, self.cache)
        self.table['jingles']['58'].update(song=7, edits=[])
        self.mapping.write_text(json.dumps(self.table))
        with self.assertRaisesRegex(ValueError, 'mapped twice'):
            prepare_music.prepare(self.output, self.converter, self.mapping, self.cache)

    def test_drums_are_rendered_from_the_rom(self):
        self.table['converter']['drum_option'] = '--drum-samples'
        self.table['drums'] = {'54': dict(sample=0, pitch=0x1000, name='tambourine')}
        self.mapping.write_text(json.dumps(self.table))
        with self.assertRaisesRegex(ValueError, 'SFC ROM'):
            prepare_music.prepare(self.output, self.converter, self.mapping, self.cache)
        manifest = prepare_music.prepare(self.output, self.converter, self.mapping, self.cache, rom=drum_rom())
        self.assertTrue((self.output / 'drums/54.wav').is_file())
        arguments = (self.output / '07.vgm.args').read_text().splitlines()
        self.assertIn(f'--drum-samples={(self.output / "drums").resolve()}', arguments)
        self.assertEqual(manifest['tracks'][0]['flags'], ['--pcm-drums', '--atten=6', '--drum-samples'])


if __name__ == '__main__':
    unittest.main()

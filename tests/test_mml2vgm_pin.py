import json
from pathlib import Path
import sys
import tempfile
import unittest
import unittest.mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common')]
import mml2vgm  # noqa: E402

PIN = 'a' * 40


def table(folder, revision=PIN):
    path = Path(folder) / 'table.json'
    path.write_text(json.dumps({'mml2vgm': {'repository': 'https://example.invalid/mml2vgm',
                                            'revision': revision}}))
    return path


def built(folder, revision=None, patch=True):
    """A stand-in compiler, with REVISION beside it where a revision is given (and the patch's line, as
    setup-mml2vgm-linux.sh writes it, unless patch is False, or the given digest)."""
    path = Path(folder) / 'mvcx64'
    path.write_text('#!/bin/true\n')
    if revision is not None:
        digest = mml2vgm.patch_digest() if patch is True else patch
        (path.parent / 'REVISION').write_text(revision + '\n' + (f'patch {digest}\n' if digest else ''))
    return path


class PinTest(unittest.TestCase):
    def test_the_table_holds_the_pin(self):
        repository, revision = mml2vgm.pinned()
        self.assertEqual(repository, 'https://github.com/kuma4649/mml2vgm')
        self.assertRegex(revision, r'^[0-9a-f]{40}$')

    def test_the_pinned_revision_passes_and_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            revision, said = mml2vgm.check(built(folder, PIN), mapping=table(folder))
            self.assertEqual(revision, PIN)
            self.assertIn(PIN[:7], said)

    def test_another_revision_stops_the_build(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError) as caught:
                mml2vgm.check(built(folder, 'b' * 40), mapping=table(folder))
            self.assertIn('b' * 7, str(caught.exception))
            self.assertIn(PIN[:7], str(caught.exception))

    def test_a_compiler_without_the_xgm2_pcm_patch_stops_the_build(self):
        # Without the patch the XGM2 export drops every PCM play command (akiyan/kamaitachi-ops#90).
        with tempfile.TemporaryDirectory() as folder:
            for patch in (False, '0' * 64):
                with self.assertRaises(ValueError) as caught:
                    mml2vgm.check(built(folder, PIN, patch=patch), mapping=table(folder))
                self.assertIn('mml2vgm-xgm2-pcm.patch', str(caught.exception))

    def test_the_patch_adds_the_switch_the_build_passes(self):
        text = mml2vgm.PATCH.read_text()
        self.assertIn('+                        case \'p\':', text)
        self.assertIn('forceXGM2PCMMode = true', text)
        self.assertEqual(mml2vgm.FORCE_XGM2_PCM, '-p+')

    def test_a_compiler_that_says_nothing_is_used_but_reported(self):
        # Not refused: a checkout that builds its own compiler keeps working, and the report says the
        # songs' levels were measured against another build.
        with tempfile.TemporaryDirectory() as folder:
            revision, said = mml2vgm.check(built(folder), mapping=table(folder))
            self.assertIsNone(revision)
            self.assertIn('does not say', said)

    def test_no_compiler_anywhere_names_the_setup_script(self):
        with tempfile.TemporaryDirectory() as folder:
            with unittest.mock.patch.dict('os.environ', {'MML2VGM': str(Path(folder) / 'missing')}):
                with self.assertRaises(ValueError) as caught:
                    mml2vgm.compiler(None, mapping=table(folder))
        self.assertIn('setup-mml2vgm-linux.sh', str(caught.exception))

    def test_the_compiler_asked_for_wins_over_the_environment(self):
        with tempfile.TemporaryDirectory() as folder:
            asked = built(folder, PIN)
            with unittest.mock.patch.dict('os.environ', {'MML2VGM': '/nowhere/mvcx64'}):
                self.assertEqual(mml2vgm.compiler(asked, mapping=table(folder)), asked)


if __name__ == '__main__':
    unittest.main()

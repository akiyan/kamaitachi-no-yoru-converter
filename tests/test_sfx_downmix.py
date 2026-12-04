"""Regression: surround/anti-phase effects must survive mono PCM conversion."""
import sys
import tempfile
import unittest
import wave
from pathlib import Path
import numpy as np
sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'converter/common'), str(Path(__file__).resolve().parents[1] / 'converter/md')]
from build_route_sfx import mono_mix_policy, low_bandwidth

class Downmix(unittest.TestCase):
    def policy(self,left,right):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'source.wav'
            with wave.open(str(path),'wb') as wav:
                wav.setparams((2,2,32000,0,'NONE','not compressed'))
                wav.writeframes(np.column_stack((left,right)).astype('<i2').tobytes())
            return mono_mix_policy(path)

    def test_opposite_phase_retains_effect(self):
        tone=np.round(6000*np.sin(np.arange(3200)*.1))
        result=self.policy(tone,-tone)
        self.assertEqual(result['method'],'phase_corrected_average')
        self.assertEqual(result['ordinary_mono_rms'],0)
        self.assertGreater(result['stereo_rms'],4000)

    def test_same_phase_keeps_authored_level(self):
        tone=np.round(6000*np.sin(np.arange(3200)*.1))
        result=self.policy(tone,tone)
        self.assertEqual(result['method'],'average')
        self.assertAlmostEqual(result['ordinary_mono_rms'],result['stereo_rms'])

    def test_silence_and_single_channel_do_not_invert(self):
        for right in (np.zeros(100),np.ones(100)*500):
            result=self.policy(np.zeros(100),right)
            self.assertEqual(result['method'],'average')
            self.assertTrue(np.isfinite(result['correlation']))

class Bandwidth(unittest.TestCase):
    def test_high_frequency_is_not_hidden_by_dc(self):
        with tempfile.TemporaryDirectory() as td:
            for frequency,expected in [(600,True),(5000,False)]:
                tone=18000+100*np.sin(2*np.pi*frequency*np.arange(32768)/32000)
                path=Path(td)/'source.wav'
                with wave.open(str(path),'wb') as wav:
                    wav.setparams((2,2,32000,0,'NONE','not compressed'))
                    wav.writeframes(np.column_stack((tone,tone)).astype('<i2').tobytes())
                self.assertEqual(low_bandwidth(path),expected)

class PCMLevels(unittest.TestCase):
    def test_gain_precedes_quantization_and_never_clips_or_peak_normalizes(self):
        from build_route_sfx import convert_pcm
        with tempfile.TemporaryDirectory() as td:
            for amplitude, limited in [(500, False), (20000, True)]:
                source=Path(td)/'source.wav';target=Path(td)/'out.pcm'
                signal=np.round(amplitude*np.sin(2*np.pi*500*np.arange(32000)/32000))
                with wave.open(str(source),'wb') as w:
                    w.setparams((2,2,32000,0,'NONE','not compressed'))
                    w.writeframes(np.column_stack((signal,signal)).astype('<i2').tobytes())
                result=convert_pcm(source,target,False)
                data=np.frombuffer(target.read_bytes(),'i1').astype(float)
                self.assertEqual(len(data)%256,0)
                self.assertLessEqual(abs(data).max(),103)
                self.assertEqual(result['level']['clipped_samples'],0)
                self.assertEqual(result['level']['peak_limited'],limited)
                self.assertLessEqual(result['level']['applied_gain_db'],9)
                if not limited:
                    self.assertEqual(result['level']['applied_gain_db'],9)
                    self.assertLess(abs(data).max(),10)

class Mix(unittest.TestCase):
    """mono_mix is the signal the port plays, which the ops measuring tool shares."""
    def test_anti_phase_is_added_back_and_ordinary_stereo_is_averaged(self):
        from build_route_sfx import mono_mix
        tone=np.round(6000*np.sin(np.arange(3200)*.1))
        anti=np.column_stack((tone,-tone))
        self.assertAlmostEqual(float(np.abs(mono_mix(anti)).max()),float(np.abs(tone).max()))
        same=np.column_stack((tone,tone))
        self.assertTrue(np.allclose(mono_mix(same),tone))

class Selectors(unittest.TestCase):
    """What a $1047 control does is read from the driver the ROM uploads, not from a table."""
    def rom(self,program):
        upload=bytearray(0x3A3F)
        aram=bytearray(0x1000)
        aram[0x931-0x800:0x933-0x800]=(0x9C0).to_bytes(2,'little')     # control 0's program
        aram[0x9C0-0x800:0x9C0-0x800+len(program)]=program
        upload+=len(aram).to_bytes(2,'little')+(0x800).to_bytes(2,'little')+aram
        upload+=bytes(4)                      # a zero size ends the upload (size and destination)
        self.assertNotEqual(len(upload)%0x8000,512)    # not taken for a headered ROM
        return bytes(upload)

    def test_a_selector_program_gives_its_number(self):
        from build_route_sfx import control_selector
        self.assertEqual(control_selector(self.rom(bytes([0x05,0x09,0xFF])),0),9)

    def test_any_other_program_is_not_a_selector(self):
        from build_route_sfx import control_selector
        self.assertIsNone(control_selector(self.rom(bytes([0x00,0x40,0xFF])),0))      # a level
        self.assertIsNone(control_selector(self.rom(bytes([0x05,0x09,0x04,0x10,0xFF])),0))   # more follows

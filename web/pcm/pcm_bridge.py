"""Synchronous Pyodide adapter for the converter's four FFmpeg command shapes."""
import re
import subprocess
import sys
import wave

from pcm_js import resample
from pyodide.ffi import to_js


def _convert(data, source_rate, rate, channels, fmt, band=0, pan=0):
    return resample(to_js(data), int(source_rate), int(rate), int(channels), fmt, band, pan).to_bytes()


def _effect(path, filters, rate, seconds):
    """MD finite effects: input trim, pan, resampling, then output duration."""
    match = re.fullmatch(r'(?:atrim=start_sample=(\d+),asetpts=PTS-STARTPTS,)?'
                         r'pan=mono\|c0=0\.5\*c0([+-])0\.5\*c1', filters)
    if not match:
        raise ValueError(f'Unsupported MD PCM filter: {filters}')
    trim, sign = match.groups()
    with wave.open(path, 'rb') as src:
        if src.getsampwidth() != 2 or src.getnchannels() != 2:
            raise ValueError('Expected stereo signed 16-bit source WAV')
        src.setpos(int(trim or 0))
        data = src.readframes(src.getnframes())
        raw = _convert(data, src.getframerate(), rate, 2, 'f32le', pan=1 if sign == '+' else -1)
    if seconds is not None:
        raw = raw[:4 * int(float(seconds) * int(rate) + 0.5)]
    return raw


def ffmpeg(args, data=None):
    """Reject new flags instead of silently approximating a changed filter graph."""
    match args:
        case ['ffmpeg', '-v', 'error', '-y', '-f', 's16le', '-ar', source, '-ac', '1', '-i', '-',
              *filters, '-ar', rate, '-c:a', 'pcm_u8', path]:
            band = 0
            if filters:
                if len(filters) != 2 or filters[0] != '-af' or not filters[1].startswith('lowpass=f='):
                    raise ValueError(f'Unsupported drum filter: {filters}')
                band = int(filters[1].removeprefix('lowpass=f='))
            raw = _convert(data, source, rate, 1, 'u8', band)
            # The MML compiler reads the PCM data chunk, not encoder metadata.
            with wave.open(path, 'wb') as dest:
                dest.setparams((1, 1, int(rate), 0, 'NONE', 'not compressed'))
                dest.writeframes(raw)
            return None
        case ['ffmpeg', '-v', 'error', '-f', 's16le', '-ar', source, '-ac', '2', '-i', '-',
              '-ar', rate, *mix, '-f', 's16le', '-'] if mix in ([], ['-ac', '1']):
            return _convert(data, source, rate, 2, 'mono' if mix else 'stereo')
        case ['ffmpeg', '-v', 'error', '-i', path, *duration, '-af', filters,
              '-ac', '1', '-ar', rate, '-f', 'f32le', '-']:
            if duration and (len(duration) != 2 or duration[0] != '-t'):
                raise ValueError(f'Unsupported MD PCM options: {duration}')
            return _effect(path, filters, rate, duration[1] if duration else None)
        case _:
            raise ValueError(f'Unsupported PCM command: {args}')


class _PCM:
    @staticmethod
    def run(args, **kwargs):
        if args[0] != 'ffmpeg':
            return subprocess.run(args, **kwargs)
        return subprocess.CompletedProcess(args, 0, stdout=ffmpeg(args, kwargs.get('input')), stderr=b'')

    @staticmethod
    def check_output(args, **kwargs):
        if args[0] != 'ffmpeg':
            return subprocess.check_output(args, **kwargs)
        return ffmpeg(args)


def install():
    """Install after importing the chosen target. Never patch subprocess globally."""
    for name in ('rom_mml', 'render_route_sfx', 'gg_sfx', 'build_route_sfx'):
        if name in sys.modules:
            sys.modules[name].subprocess = _PCM

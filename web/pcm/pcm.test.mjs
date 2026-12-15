import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { loadPyodide } from 'pyodide';
import { resample } from './pcm.mjs';

test('very short PCM flush and unsupported conversion', () => {
  assert.equal(resample(new Uint8Array(20), 32040, 13300, 1, 'u8').length, 0);
  assert.deepEqual(resample(new Uint8Array(160), 32040, 13300, 1, 'u8'), new Uint8Array(33).fill(128));
  assert.throws(() => resample(new Uint8Array(20), 32040, 13300, 1, 'mp3'), RangeError);
});

test('Pyodide: synthetic BGM drums and effects match the CLI', async () => {
  const runtime = new URL('../public/runtime/', import.meta.url);
  const py = await loadPyodide({ indexURL: fileURLToPath(new URL('python/', runtime)) });
  py.registerJsModule('pcm_js', { resample });
  py.unpackArchive(new Uint8Array(readFileSync(new URL('conversion.zip', runtime))), 'zip');
  await py.loadPackage('numpy');
  py.runPython(readFileSync(new URL('check_pcm.py', import.meta.url), 'utf8'));
  // python web/pcm/check_pcm.py, FFmpeg 8.0.1 x86-64 AVX/FMA3.
  assert.deepEqual(JSON.parse(py.runPython('digests')), {
    stereo: '89ad19ea71b586214a9a33bd917f7e707864becf30839d30e22b79171c1739e9',
    gg: '89743a0369dcc355ca3154ad8bd888094ac33db62cab05d09a409fc2036d46f8',
    drums: 'f9a11223ab7ad3653bd803a7aecd424cf7ccdcd7a23520adf986ab26dc15097b',
    md: '9d73c22969e1325809736bd9696feb8210ddd5d78fa4380ad8be396de244e5e0',
  });
});

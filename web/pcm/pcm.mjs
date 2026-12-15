// The converter only needs whole buffers at a small set of rational rates.
// Match the CLI's FFmpeg 8 defaults without a codec, media container or process.
const f32 = Math.fround;
const clip = x => Math.min(32767, Math.max(-32768, x));
const banks = new Map();

function nearestEven(value) {
  const n = Math.round(value);
  return value === n - 0.5 ? n - (n & 1) : n;
}

// Modified Bessel I0, evaluated by its convergent series (0 <= x <= 9).
function i0(x) {
  let term = 1, sum = 1;
  for (let k = 1; term > sum * Number.EPSILON; ++k) {
    term *= (x / (2 * k)) ** 2;
    sum += term;
  }
  return sum;
}

function filterBank(sourceRate, rate, fixed) {
  const key = `${sourceRate}:${rate}:${fixed}`;
  if (banks.has(key)) return banks.get(key);
  let a = sourceRate, b = rate;
  while (b) [a, b] = [b, a % b];
  const phases = rate / a, step = sourceRate / a;
  if (phases > 1024) throw new RangeError('PCM rate requires interpolated filters');

  // Kaiser-windowed sinc: cutoff .97, beta 9, 32 taps before stretching.
  const cutoff = Math.min(1, 0.97 * rate / sourceRate);
  const half = Math.ceil(16 / cutoff);
  let gain = 0;
  const filters = Array.from({length: phases}, (_, phase) => {
    const taps = new Float64Array(2 * half);
    for (let k = 0; k < taps.length; ++k) {
      const distance = k - (half - 1) - phase / phases;
      const angle = Math.PI * distance * cutoff;
      const sinc = angle === 0 ? 1 : cutoff === 1 && phase === 0 ? 0 : Math.sin(angle) / angle;
      taps[k] = sinc * i0(9 * Math.sqrt(Math.max(0, 1 - (distance / half) ** 2)));
      if (!phase) gain += taps[k];
    }
    if (fixed) return Int16Array.from(taps, t => clip(nearestEven(f32(t * 32768 / gain))));
    return Float32Array.from(taps, t => t / gain);
  });
  const bank = {filters, half, step, phases};
  banks.set(key, bank);
  return bank;
}

// XGM v1 plays the half-band drums at the full rate. Direct-form I lowpass,
// Q=0.707. Keep fractional filter state, truncating only the PCM output.
function lowpass(samples, frequency, rate) {
  const w = 2 * Math.PI * frequency / rate;
  const alpha = Math.sin(w) / (2 * 0.707);
  const b = f32((1 - Math.cos(w)) / (2 * (1 + alpha)));
  const a1 = f32(2 * Math.cos(w) / (1 + alpha)), a2 = f32((alpha - 1) / (1 + alpha));
  let x1 = 0, x2 = 0, y1 = 0, y2 = 0;
  for (let i = 0; i < samples.length; ++i) {
    const x = samples[i];
    const oddTail = i === samples.length - 1 && samples.length % 2;
    const p = f32(f32((oddTail ? x : x2) * b) + f32(x1 * (2 * b)));
    const q = f32(p + f32((oddTail ? x2 : x) * b));
    const y = oddTail ? f32(f32(q + f32(y1 * a1)) + f32(y2 * a2))
                      : f32(f32(q + f32(y2 * a2)) + f32(y1 * a1));
    x2 = x1; x1 = x; y2 = y1; y1 = y;
    samples[i] = clip(y);
  }
}

// Float32 reduction order matters at the s16 and DAC quantization thresholds.
// Reproduce the reference x86-64 AVX/FMA3 eight parallel accumulators.
function dot(samples, offset, taps, lanes) {
  lanes.fill(0);
  for (let k = 0; k < taps.length; ++k) lanes[k & 7] += samples[offset + k] * taps[k];
  for (let k = 0; k < 4; ++k) lanes[k] += lanes[k + 4];
  return f32(f32(lanes[0] + lanes[2]) + f32(lanes[1] + lanes[3]));
}

function drum(samples, offset, taps) {
  let sum = 16384;
  for (let k = 0; k < taps.length; ++k) sum += samples[offset + k] * taps[k];
  return (clip(sum >> 15) >> 8) + 128;
}

// The left reflection excludes the first sample. At EOF the last sample is
// repeated, but only half of the unconsumed samples are available for padding.
function outputFrames(n, {step, phases, half}) {
  if (n <= 2 * half) {
    const padded = n + Math.ceil(n / 2);
    return padded <= 2 * half ? 0 : Math.ceil((padded - half) * phases / step);
  }
  const complete = Math.ceil((n - half) * phases / step);
  const pending = n - Math.floor(complete * step / phases) + half - 1;
  return Math.ceil((n + Math.ceil(pending / 2) - half) * phases / step);
}

/** Convert interleaved s16le to raw PCM. `pan` is the sign of the right
 * channel for MD's phase-corrected mix; the GG automatic mix stays float. */
export function resample(bytes, sourceRate, rate, channels, format, band = 0, pan = 0) {
  const fixed = format === 'u8';
  const stereo = format === 'stereo';
  const md = format === 'f32le';
  if (!Number.isInteger(rate) || rate < 4000 || rate > 44100 ||
      ![32040, 44100].includes(sourceRate) || (!fixed && !stereo && !md && format !== 'mono') ||
      channels !== (fixed ? 1 : 2) || bytes.byteLength % (2 * channels) ||
      (md ? Math.abs(pan) !== 1 : pan !== 0) || (band && !fixed)) {
    throw new RangeError('Unsupported PCM conversion');
  }
  const src = new Int16Array(bytes.buffer, bytes.byteOffset, bytes.byteLength / 2);
  const n = src.length / channels;
  const bank = filterBank(sourceRate, rate, fixed);
  const {half, phases, step, filters} = bank;
  const count = outputFrames(n, bank);
  // GG's implicit channel conversion follows resampling of both planes.
  // MD's explicit pan filter instead mixes signed 16-bit samples beforehand.
  const downmix = format === 'mono';
  const planes = stereo || downmix ? 2 : 1;
  const left = downmix ? new Float32Array(count) : null;
  const Output = fixed ? Uint8Array : md ? Float32Array : Int16Array;
  const output = new Output(stereo ? 2 * count : count);
  const lanes = new Float32Array(8);
  for (let ch = 0; ch < planes && count; ++ch) {
    const Plane = fixed ? Int16Array : Float32Array;
    const padded = new Plane(n + 2 * half);
    const data = padded.subarray(half - 1, half - 1 + n);
    if (fixed) {
      data.set(src);
      if (band) lowpass(data, band, sourceRate);
    } else {
      for (let i = 0; i < n; ++i) {
        if (md) {
          // Saturate a full-scale difference on complete SIMD blocks. Only
          // the scalar tail stores the rounded value directly as a short.
          const average = (src[i * 2] + pan * src[i * 2 + 1] + 1) >> 1;
          data[i] = i < n - n % 16 ? clip(average) : average << 16 >> 16;
        }
        else data[i] = src[i * 2 + ch];
      }
    }
    for (let i = 0; i < half; ++i) {
      if (i < half - 1) padded[half - 2 - i] = data[i + 1];
      padded[half - 1 + n + i] = data[n - 1 - i];
    }
    for (let i = 0, pos = 0; i < count; ++i, pos += step) {
      const taps = filters[pos % phases], start = Math.floor(pos / phases);
      if (fixed) output[i] = drum(padded, start, taps);
      else {
        const value = dot(padded, start, taps, lanes);
        if (md) output[i] = value / 32768;
        else if (stereo) output[2 * i + ch] = clip(nearestEven(value));
        else if (!ch) left[i] = value;
        else output[i] = clip(nearestEven(f32((left[i] + value) * 0.5)));
      }
    }
  }
  return new Uint8Array(output.buffer);
}

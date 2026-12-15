// Keep the same SPC alive across play, the selector and each marker poll.
export function effects(spc, rom) {
  return {
    boot() {
      const host = new spc.Host(rom);
      host.boot();
      return host;
    },
    frame(host, count) {
      const { regs, signed, ram } = host.dsp;
      const voices = [];
      const gain = (left, right) => (Math.abs(signed[left]) + Math.abs(signed[right])) / 256;
      for (let i = 0; i < 8; i++) {
        const keyed = Boolean(host.keyed & (1 << i));
        if (host.level[i] < count && !keyed) {
          voices.push(null);
          continue;
        }
        const base = i << 4, srcn = regs[base + 4], dir = regs[0x5d];
        const entry = (dir << 8) + srcn * 4;
        const noise = Boolean(regs[0x3d] & (1 << i));
        const sample = noise ? null : [dir, srcn, ...ram.subarray(entry, entry + 4)]
          .map(byte => byte.toString(16).padStart(2, '0')).join('');
        voices.push({ level: host.level[i] / count, srcn, noise, keyed, sample,
          pitch: regs[base + 2] | ((regs[base + 3] & 63) << 8),
          volume: gain(base, base + 1), echo: Boolean(regs[0x4d] & (1 << i)) });
      }
      return JSON.stringify({ voices, noise_clock: regs[0x6c] & 31,
        master: gain(0xc, 0x1c), echo: gain(0x2c, 0x3c) });
    },
  };
}

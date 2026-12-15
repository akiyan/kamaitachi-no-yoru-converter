export function resample(bytes: Uint8Array, sourceRate: number, rate: number, channels: number,
  format: 'u8' | 'stereo' | 'mono' | 'f32le', band?: number, pan?: number): Uint8Array;

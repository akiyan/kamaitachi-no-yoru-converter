// Original, asset-free CPU probes: increment the first SRAM byte at power-on.
export function probe(target) {
  const data = new Uint8Array(0x10000);
  if (target === 'gg') {
    data.set([
      0x3e, 8, 0x32, 0xfc, 0xff, // select cartridge RAM
      0x21, 0, 0x80, 0x34,       // inc ($8000)
      0xdb, 0xdc, 0xe6, 0x3f,    // poll pad, active low
      0x47, 0x3a, 1, 0x80, 0xb8, // only update on change
      0x28, 0xf5, 0x78, 0x32, 1, 0x80, 0x18, 0xef,
    ]);
  } else {
    const view = new DataView(data.buffer);
    view.setUint32(0, 0xffff00);
    view.setUint32(4, 0x200);
    data.set(new TextEncoder().encode('SEGA MEGA DRIVE '), 0x100);
    data.set([0x52, 0x41, 0xf8, 0x20], 0x1b0);
    view.setUint32(0x1b4, 0x200000);
    view.setUint32(0x1b8, 0x20ffff);
    data[0x1f0] = 0x4a;
    data.set([
      0x13, 0xfc, 0, 1, 0, 0xa1, 0x30, 0xf1, // enable SRAM
      0x52, 0x39, 0, 0x20, 0, 1,             // addq.b #1,($200001)
      0x60, 0xfe,                            // bra.s *
    ], 0x200);
  }
  return data;
}

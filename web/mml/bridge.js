import { dotnet } from './_framework/dotnet.js';

let ready;

/** Load once in a dedicated module worker. No I/O outside worker memory after init. */
export function initMml() {
  return ready ??= load();
}

async function load() {
  const runtime = await dotnet.withConfig({ cacheBootResources: false }).create();
  const { Mml } = await runtime.getAssemblyExports('Mml.dll');
  Mml.Initialize();

  /** @param {string} gwi @param {Record<string, Uint8Array>} pcm */
  return function compileMml(gwi, pcm = {}) {
    try {
      for (const [name, data] of Object.entries(pcm)) Mml.AddPcm(name, data);
      const report = Mml.Compile(gwi);
      if (!report.includes(' Errors : 0')) throw new Error(`mml2vgm failed:\n${report}`);
      return { ext: Mml.Extension(), data: Mml.Output(), report };
    } finally {
      Mml.Clear();
    }
  };
}

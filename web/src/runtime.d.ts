declare module '*/runtime/mml/bridge.js' {
  export function initMml(): Promise<(gwi: string, pcm: Record<string, Uint8Array>) => {
    data: Uint8Array; ext: string; report: string;
  }>;
}

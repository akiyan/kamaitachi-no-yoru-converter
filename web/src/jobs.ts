export const machines = {md: 'MD', gg: 'GG', msx: 'MSX2'};
export const formats = {main: '本編', playlist: 'プレイリスト'};
const extensions = {md: 'bin', gg: 'gg', msx: 'rom'};
export type Target = keyof typeof machines;
export type Kind = keyof typeof formats;
export type Job = {target: Target; kind: Kind};
export type Request = {base: string; source: ArrayBuffer; job: Job};
export type Response =
  | {type: 'ready'}
  | {type: 'progress'; label: string; fraction: number}
  | {type: 'detail'; label: string; done: number; total: number; unit: string}
  | {type: 'output'; job: Job; data: Uint8Array<ArrayBuffer>}
  | {type: 'error'; message: string}
  | {type: 'done'};

export function plan(targets: string[], kinds: string[]): Job[] {
  const selected = (Object.keys(machines) as Target[]).filter(key => targets.includes(key));
  return selected.flatMap(target => (Object.keys(formats) as Kind[])
    .filter(key => kinds.includes(key)).map(kind => ({target, kind})));
}

export function filename({target, kind}: Job) {
  const suffix = kind === 'main' ? '' : '-playlist';
  return `kamaitachi-${machines[target].toLowerCase()}${suffix}.${extensions[target]}`;
}

export async function verify(file: Blob): Promise<ArrayBuffer> {
  // Mirror prepare_source.prepare, accepting only the optional 512-byte copier header.
  const offset = file.size - 0x300000;
  if (offset !== 0 && offset !== 512) throw Error('容量が異なります。24 Mbit のSFC版ROMを選んでください。');
  if (!crypto.subtle) throw Error('ROMの照合には HTTPS または localhost が必要です。');
  const data = await file.slice(offset).arrayBuffer();
  const hash = new Uint8Array(await crypto.subtle.digest('SHA-1', data));
  if (Array.from(hash, x => x.toString(16).padStart(2, '0')).join('') !== '4c8f357bd86f9ed909d6a89afb0dbe74913fb333') {
    throw Error('対応するSFC版ROMと一致しません。読み出したファイルを確認してください。');
  }
  return data;
}

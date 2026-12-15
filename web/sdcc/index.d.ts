interface FileSystem {
  readFile(path: string): Uint8Array
  readdir(path: string): string[]
  writeFile(path: string, data: Uint8Array): void
}

export function loadSdcc(baseURL: string | URL): Promise<(argv: string[], fs: FileSystem) => number>

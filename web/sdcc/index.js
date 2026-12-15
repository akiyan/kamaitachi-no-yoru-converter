// Only the command shapes used by gg_rom.build and msx_rom.build are supported.
// Keep each main()'s globals and temporary files private, as on the CLI.
const basename = path => path.slice(path.lastIndexOf('/') + 1)
const dirname = path => path.slice(0, path.lastIndexOf('/') + 1) || './'

async function bytes(url) {
  const response = await fetch(url)
  if (!response.ok) throw new Error(`${response.status}: ${url}`)
  return new Uint8Array(await response.arrayBuffer())
}

async function tool(base, name) {
  const url = new URL(`${name}.mjs`, base)
  const [{ default: create }, wasmBinary] = await Promise.all([
    import(/* @vite-ignore */ url.href),
    bytes(new URL(`${name}.wasm`, base)).then(data => WebAssembly.compile(data)),
  ])
  return (args, inputs) => {
    const messages = []
    const log = line => messages.push(line)
    const { FS, callMain } = create({ thisProgram: name, wasmBinary, print: log, printErr: log })
    for (const [path, data] of Object.entries(inputs)) {
      FS.mkdirTree(dirname(path))
      FS.writeFile(path, data)
    }
    const code = callMain([...args]) // Emscripten prepends thisProgram in place.
    if (code) throw new Error(`${name} ${args.join(' ')} (${code})\n${messages.join('\n')}`)
    if (messages.length) console.warn(messages.join('\n'))
    return FS
  }
}

// SDCC -mz80 --opt-code-speed -V, without the host's include directories.
const defines = [
  '__SDCC_STACK_AUTO', '__SDCC_CHAR_UNSIGNED', '__SDCC_OPTIMIZE_SPEED',
  '__SDCC_INT_LONG_REENT', '__SDCC_FLOAT_REENT', '__SDCCCALL=1', '__SDCC=4_5_0',
  '__SDCC_VERSION_MAJOR=4', '__SDCC_VERSION_MINOR=5', '__SDCC_VERSION_PATCH=0',
  '__SDCC_REVISION=15242', '__SDCC_z80', '__STDC_NO_COMPLEX__=1', '__STDC_NO_THREADS__=1',
  '__STDC_NO_ATOMICS__=1', '__STDC_NO_VLA__=1', '__STDC_ISO_10646__=201409L',
  '__SIZEOF_FLOAT__=4', '__SIZEOF_DOUBLE__=4', '__SDCC_BITINT_MAXWIDTH=64',
].map(d => `-D${d}`)

/** Preload before conversion. The returned subprocess adapter is synchronous. */
export async function loadSdcc(baseURL) {
  const [cpp, cc, as, ld, stringH, z80] = await Promise.all([
    ...['mcpp', 'sdcc', 'sdasz80', 'sdldz80'].map(name => tool(baseURL, name)),
    bytes(new URL('string.h', baseURL)), bytes(new URL('z80.lib', baseURL)),
  ])

  return function run(argv, fs) {
    const [program, ...args] = Array.from(argv, String)
    const out = args.indexOf('-o')
    if (out < 0 || !args[out + 2]) throw new Error(`Missing -o or input: ${program}`)
    const options = args.slice(0, out)
    const [target, ...sources] = args.slice(out + 1)
    const output = basename(target)
    const source = sources[0]
    const input = basename(source)
    if (basename(program) === 'sdasz80') {
      const obj = as([...options, '-o', output, input], { [input]: fs.readFile(source) })
      fs.writeFile(target, obj.readFile(output))
    } else if (basename(program) !== 'sdcc' || !options.includes('-mz80')) {
      throw new Error(`Unsupported Z80 command: ${program} ${args.join(' ')}`)
    } else if (options.includes('-c')) {
      // Copy only source, local headers and generated layout.h; never mount the ROM tree.
      const files = { [input]: fs.readFile(source), '/include/string.h': stringH }
      const dirs = [dirname(source)]
      const flags = []
      for (let i = 0; i < options.length; i++) {
        if (options[i] === '-I') dirs.push(`${options[++i]}/`)
        else if (options[i] !== '-c') flags.push(options[i])
      }
      const includes = dirs.map((dir, i) => {
        for (const file of fs.readdir(dir)) {
          if (file.endsWith('.h')) files[`/inc${i}/${file}`] = fs.readFile(dir + file)
        }
        return `-I/inc${i}`
      })
      const pre = cpp(['-e', 'utf8', '-V', '201112L', ...defines, ...includes, '-I/include', input, 'input.i'], files)
      const asm = output.replace(/\.rel$/, '.asm')
      const code = cc([...flags, '-S', '-o', asm, input], {
        [input]: files[input], '/tmp/input.i': pre.readFile('input.i'),
      })
      const obj = as(['-plosgffw', output, asm], { [asm]: code.readFile(asm) })
      fs.writeFile(target, obj.readFile(output))
    } else {
      // Let SDCC write the actual linker script, preserving object order and bank flags.
      const objects = Object.fromEntries(sources.map(path => [basename(path), fs.readFile(path)]))
      const files = { ...objects, '/usr/share/sdcc/lib/z80/z80.lib': z80 }
      const script = cc([...options, '-o', output, ...sources.map(basename)], files)
      const lk = output.replace(/\.ihx$/, '.lk')
      const result = ld(['-nf', lk], { ...files, [lk]: script.readFile(lk) })
      for (const ext of ['.ihx', '.map', '.noi']) {
        fs.writeFile(target.replace(/\.ihx$/, ext), result.readFile(output.replace(/\.ihx$/, ext)))
      }
    }
    return 0
  }
}

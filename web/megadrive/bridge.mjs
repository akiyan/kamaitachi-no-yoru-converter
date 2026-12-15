// The tools have no direct access to Pyodide's filesystem or the cartridge.
// Give each invocation a fresh MEMFS with only its declared inputs and copy
// back only its output. No network I/O after init(), even on compiler errors.
export async function init(fs, read = async url => {
  const response = await fetch(url);
  if (!response.ok) throw Error(`MD compiler (${response.status})`);
  return response.arrayBuffer();
}) {
  const tools = new Map();
  for (const name of ['cc1-m68k', 'm68k-elf-as', 'm68k-elf-ld']) {
    const {default: create} = await import(`./${name}.mjs`);
    const compiled = await WebAssembly.compile(await read(new URL(`${name}.wasm`, import.meta.url)));
    tools.set(name, print => create({compiled, noInitialRun: true, print, printErr: print}));
  }
  return {run(root, command) {
    const {name, args, inputs, output} = JSON.parse(command);
    const messages = [];
    const tool = tools.get(name)(line => messages.push(line));
    for (const file of inputs) {
      if (file.includes('/')) tool.FS.mkdirTree(file.slice(0, file.lastIndexOf('/')));
      tool.FS.writeFile(file, fs.readFile(`${root}/${file}`));
    }
    const code = tool.callMain([...args, '-o', output]);
    if (code !== 0) throw Error(`${name} (${code}): ${messages.join('\n').slice(0, 3000)}`);
    fs.writeFile(`${root}/${output}`, tool.FS.readFile(output));
  }};
}

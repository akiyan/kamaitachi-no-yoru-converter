"""Build the MD compiler and a source-only-input SDK. No conversion workspace needed."""

import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile


HERE = Path(__file__).resolve().parent
ENGINE = HERE.parents[1] / 'targets/md/engine'
SGDK = ENGINE / 'vendor/sgdk'
PACKAGE = 'romdev-toolchain-m68k-gcc-0.4.2.tgz'
URL = 'https://registry.npmjs.org/romdev-toolchain-m68k-gcc/-/' + PACKAGE
SHA256 = 'c21368fd6c158278af9a7b91043a7c00193841802073312bd60e9db48a5677bc'
TOOLS = ('cc1-m68k', 'm68k-elf-as', 'm68k-elf-ld')
STATIC = ('culprit', 'fade_lut', 'novel', 'save_store')
ASSEMBLY = ('glyph_a', 'iris_a', 'snow_a')
DYNAMIC = ('credits', 'main', 'profile', 'textfb')


def checked(data, digest, name):
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f'Unexpected {name}; check the pinned toolchain and rebuild the SGDK')
    return data


def worker_glue(source):
    # romdev builds modularized Emscripten tools for Node. Remove Node startup
    # and replace the async loader with a precompiled WebAssembly.Module. Each
    # synchronous invocation gets a *new* instance, C statics and private MEMFS.
    def replace(start, end, replacement):
        nonlocal source
        first = source.index(start)
        last = source.index(end, first + len(start))
        source = source[:first] + replacement + source[last:]

    replace('async function ', '(moduleArg=', 'function createTool')
    replace('var ENVIRONMENT_IS_WORKER=', 'var arguments_=', 'var ENVIRONMENT_IS_WORKER=true;')
    replace('if(ENVIRONMENT_IS_NODE){var fs=', 'var out=console.log', '')
    replace('if(ENVIRONMENT_IS_NODE){var nodeCrypto=', 'return view=>crypto.getRandomValues', '')
    replace('if(ENVIRONMENT_IS_NODE){var BUFSIZE=', 'if(!result){return null}', '')
    replace('function findWasmBinary()', 'function getWasmImports()', '')
    replace('async function createWasm()', 'class ExitStatus',
            'function createWasm(){wasmExports=new WebAssembly.Instance(Module.compiled,'
            'getWasmImports()).exports;assignWasmExports(wasmExports);updateMemoryViews();}')
    replace('wasmExports=await (createWasm());', 'run();', 'createWasm();')
    if any(marker in source for marker in ('ENVIRONMENT_IS_NODE', 'require(', 'process.', 'fetch(')):
        raise ValueError('Unexpected Node or network dependencies in the worker')
    notice = '// Modified on 2026-12-15 for Web Worker use; see SOURCES.txt and COPYING.\n'
    return notice + source[:source.index('export default ')] + 'export default createTool;\n'


def tools(runtime, archive):
    # Neither execute npm scripts nor extract the package tree. In particular
    # its share/ (unrelated target libraries, etc.) is NOT a build input.
    checked(archive, SHA256, PACKAGE)
    runtime.mkdir(parents=True, exist_ok=True)
    allowed = {'bridge.mjs', 'SOURCES.txt', 'build.py', 'COPYING', 'COPYING.RUNTIME', 'SGDK-LICENSE.txt'}
    allowed.update(tool + ext for tool in TOOLS for ext in ('.wasm', '.mjs'))
    if any(item.name not in allowed or item.is_symlink() for item in runtime.iterdir()):
        raise ValueError('Use a clean MD runtime output directory')
    with tarfile.open(fileobj=io.BytesIO(archive), mode='r:gz') as tar:
        for name in TOOLS:
            for ext in ('.wasm', '.mjs'):
                member = tar.getmember('package/wasm/' + name + ext)
                if not member.isfile():
                    raise ValueError(member.name)
                data = tar.extractfile(member).read()
                if ext == '.mjs':
                    data = worker_glue(data.decode()).encode()
                (runtime / (name + ext)).write_bytes(data)
    for name in ('bridge.mjs', 'SOURCES.txt', 'build.py'):
        shutil.copyfile(HERE / name, runtime / name)
    shutil.copyfile('/usr/share/common-licenses/GPL-3', runtime / 'COPYING')
    shutil.copyfile(SGDK / 'COPYING.RUNTIME', runtime / 'COPYING.RUNTIME')
    shutil.copyfile(SGDK / 'license.txt', runtime / 'SGDK-LICENSE.txt')


def sdk(work):
    pin = json.loads((ENGINE / 'sgdk.json').read_text())
    if subprocess.check_output(['git', '-C', SGDK, 'rev-parse', 'HEAD'], text=True).strip() != pin['revision']:
        raise ValueError('Install the pinned SGDK with scripts/setup-sgdk-linux.sh')
    subprocess.run(['git', '-C', SGDK, 'diff', '--exit-code', '--quiet', 'HEAD', '--',
                    'inc', 'res/libres.h', 'md.ld', 'src/boot/sega.s', 'lib/libgcc.a',
                    'license.txt', 'COPYING.RUNTIME'], check=True)
    if subprocess.check_output(['git', '-C', SGDK, 'ls-files', '--others', 'inc', 'src/boot']):
        raise ValueError('Untracked headers in the pinned SGDK')
    mars = Path(os.environ.get('MARSDEV', Path.home() / 'toolchains/mars')).resolve()
    prefix = str(mars / 'm68k-elf/bin/m68k-elf-')
    gcc = prefix + 'gcc'
    if subprocess.check_output([gcc, '-dumpfullversion'], text=True).strip() != '13.1.0':
        raise ValueError('Expected MARSDEV m68k-elf-gcc 13.1.0')
    flags = ['-std=gnu11', '-DPORT_SOURCE_GLYPHS', '-DSGDK_GCC', '-m68000', '-fno-builtin',
             '-ffunction-sections', '-fdata-sections', '-fms-extensions', '-O3', '-fno-web',
             '-fno-gcse', '-fomit-frame-pointer', '-I' + str(SGDK / 'inc'), '-I' + str(SGDK / 'res')]

    def run(*cmd):
        subprocess.run(cmd, cwd=work, check=True)

    # Only named, checked-in engine sources, never an existing build directory.
    src = ENGINE / 'src'
    files = {f'src/{name}.h': (src / f'{name}.h').read_bytes()
             for name in (*STATIC, 'savegame', 'credits', 'profile', 'textfb')}
    for name in DYNAMIC:
        files[f'src/{name}.c'] = (src / f'{name}.c').read_bytes()
    deps = subprocess.check_output([gcc, *flags, '-M', src / 'novel.c'], text=True)
    for name in deps.replace('\\\n', ' ').split():
        header = Path(name)
        if header.is_relative_to(SGDK) and header.suffix == '.h':
            files[header.relative_to(SGDK).as_posix()] = header.read_bytes()
    files['md.ld'] = (SGDK / 'md.ld').read_bytes()
    # Use native code only from the fork's fat objects, never LTO bytecode.
    run(prefix + 'objcopy', '-D', '--strip-debug', '-R', '.gnu.lto_*', SGDK / 'lib/libmd.a', 'libmd.a')
    files['libmd.a'] = checked((work / 'libmd.a').read_bytes(),
                               'c808ba0c51603318e52ee1ccb1baab442cc7b9e40080eeea895d2981ce1d5781', 'libmd.a')
    libgcc = Path(subprocess.check_output([gcc, '-m68000', '-print-libgcc-file-name'], text=True).strip())
    for name, path, digest in (
            ('libgcc.a', SGDK / 'lib/libgcc.a', 'ecbe7fac154c9ae1e44db135486b232cfd57badbc6806981fd0410e9edf81029'),
            ('mars.a', libgcc, '508922e99d66a86b01b4ec8f1a776f3cfed810c37ab8a334b05e9c59c58bf028')):
        checked(path.read_bytes(), digest, name)
        run(prefix + 'objcopy', '-D', '--strip-debug', path, name)
        files[name] = (work / name).read_bytes()
    asm = ['-x', 'assembler-with-cpp', '-Wa,--register-prefix-optional,--bitwise-or']
    for name in STATIC:
        run(gcc, *flags, '-c', src / f'{name}.c', '-o', 'unit.o')
        files[f'c/{name}.o'] = (work / 'unit.o').read_bytes()
    for name in ASSEMBLY:
        run(gcc, *flags, *asm, '-c', src / f'{name}.s', '-o', 'unit.o')
        files[f'asm/{name}.o'] = (work / 'unit.o').read_bytes()
    (work / 'out').mkdir()
    for mapper in ('sega', 'everdrive-ssf'):
        defines = [] if mapper == 'sega' else ['-DPORT_EVERDRIVE_SSF']
        run(gcc, *flags, *defines, '-c', src / 'boot/rom_head.c', '-o', 'head.o')
        run(prefix + 'objcopy', '-O', 'binary', 'head.o', 'out/rom_head.bin')
        run(gcc, *flags, *defines, *asm, '-c', SGDK / 'src/boot/sega.s', '-o', 'boot.o')
        run(gcc, *flags, *defines, '-c', src / 'savegame.c', '-o', 'savegame.o')
        for name in ('boot.o', 'savegame.o'):
            files[f'{mapper}/{name}'] = (work / name).read_bytes()
    return files


def main():
    out = HERE / 'out'
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        files = sdk(Path(temp))
    with zipfile.ZipFile(out / 'sdk.zip', 'w') as bundle:
        for path, data in sorted(files.items()):
            bundle.writestr(zipfile.ZipInfo(path), data, compress_type=zipfile.ZIP_DEFLATED)
    local = os.environ.get('M68K_WASM_TGZ')
    if local:
        archive = Path(local).read_bytes()
    else:
        with urllib.request.urlopen(URL, timeout=60) as response:
            archive = response.read()
    tools(out / 'runtime', archive)


if __name__ == '__main__':
    main()

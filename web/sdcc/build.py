"""Build the Z80 tools for a Web Worker. No converter output is an input."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import urllib.request


HERE = Path(__file__).resolve().parent
FILES = {
    'sdcc_4.5.0+dfsg.orig.tar.xz': 'f7af2c454c398a70393cbbbbb9c809e21cedbeb7d284a0a445120743ebc873b8',
    'sdcc_4.5.0+dfsg-4.debian.tar.xz': '7ce9abc50380a1bc3479ca363457f677f3729be3525233cef7e627860ec3d5fb',
    'sdcc-libraries_4.5.0+dfsg-4_all.deb': 'eef300c34d0cfdb18f6e809e3f3da2287b17623a421c1a3993b32547fcd52120',
    'mcpp_2.7.2.orig.tar.gz': '3b9b4421888519876c4fc68ade324a3bbd81ceeb7092ecdbbc2055099fcb8864',
    'mcpp_2.7.2-5.3.debian.tar.xz': '280ba2407e3251d406eb1aeb70fb8219d191ced28a56245c4beda0db461f174a',
}
FLAGS = ('-O2 -sMODULARIZE -sEXPORT_ES6 -sWASM_ASYNC_COMPILATION=0 -sENVIRONMENT=worker '
         '-sALLOW_MEMORY_GROWTH -sSTACK_SIZE=4194304 -sINVOKE_RUN=0 -sEXIT_RUNTIME '
         '-sEXPORTED_RUNTIME_METHODS=FS,callMain -sINCOMING_MODULE_JS_API=print,printErr,wasmBinary,thisProgram')


def run(cwd, *args):
    subprocess.run(args, cwd=cwd, check=True)


def prepare(root, archives):
    for name, digest in FILES.items():
        package = 'sdcc' if name.startswith('sdcc') else 'mcpp'
        path = root / name
        if archives:
            shutil.copyfile(archives / name, path)
        else:
            url = f'https://deb.debian.org/debian/pool/main/{package[0]}/{package}/{name}'
            with urllib.request.urlopen(url, timeout=120) as response:
                path.write_bytes(response.read())
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f'Unexpected SHA-256: {name}')
        if name.endswith('.deb'):
            run(root, 'dpkg-deb', '-x', name, 'libraries')
        else:
            dest = root / package
            dest.mkdir(exist_ok=True)
            run(dest, 'tar', '-xf', path, '--strip-components=1' if '.orig.' in name else '--strip-components=0')
    for package in ('sdcc', 'mcpp'):
        dest = root / package
        patches = dest / 'debian/patches'
        for patch in (patches / 'series').read_text().splitlines():
            run(dest, 'patch', '-p1', '-i', patches / patch)


def patched(path, replacements):
    text = path.read_text()
    for old, new in replacements.items():
        if text.count(old) != 1:
            raise ValueError(f'Expected one occurrence of {old} in {path}')
        text = text.replace(old, new)
    return text


def compile_tools(root, boost):
    sdcc = root / 'sdcc'
    mcpp = root / 'mcpp'
    # Use only the Boost headers, not the native system C/C++ headers, with em++.
    (root / 'include').mkdir()
    (root / 'include/boost').symlink_to(boost.resolve(), target_is_directory=True)
    disable = ('non-free ucsim device-lib sdcdb sdbinutils packihx sdcpp').split()
    ports = 'mcs51 ds390 ds400 pic14 pic16 hc08 s08 stm8 pdk13 pdk14 pdk15 mos6502 mos65c02 f8'.split()
    run(sdcc, './configure', '--prefix=/usr', f'CPPFLAGS=-I{root}/include',
        *(f'--disable-{d}' for d in disable), *(f'--disable-{p}-port' for p in ports))
    # configure runs on 64-bit Linux, but SDCC itself will run on wasm32.
    conf = sdcc / 'sdccconf.h'
    conf.write_text(patched(conf, {
        '#define SIZEOF_LONG 8': '#define SIZEOF_LONG 4',
        '#define HAVE_BACKTRACE_SYMBOLS_FD 1': '#undef HAVE_BACKTRACE_SYMBOLS_FD',
    }))
    main = sdcc / 'src/SDCCmain.c'
    main.write_text(patched(main, {
        'yyin = sdcc_popen (buf);': 'yyin = fopen ("/tmp/input.i", "r");',
        'int cl = sdcc_pclose (yyin);': 'int cl = fclose (yyin);',
        'system_ret = sdcc_system (tb);': 'system_ret = 0; /* Worker invokes sdldz80 on our .lk. */',
    }))
    allocator = sdcc / 'src/SDCCralloc.hpp'
    shutil.copyfile(HERE / 'selection.hpp', allocator.parent / 'selection.hpp')
    marker = 'template <class I_t>\nfloat compatibility_cost'
    allocator.write_text(patched(allocator, {
        marker: '#include "selection.hpp"\n\n' + marker,
    }).replace('std::nth_element(arep,', 'select_assignments(arep,'))
    make = ['make', '-j2', 'CC=emcc', 'EXEEXT=.mjs', 'LDFLAGS=' + FLAGS]
    # The upstream rules don't list the generated headers for every object.
    run(sdcc / 'src', 'make', 'SDCCy.h', 'reswords.h', 'version.h')
    run(sdcc / 'src', *make, 'CXX=em++', 'AR=emar', 'RANLIB=emranlib', 'CFLAGS=-O2 -std=gnu17',
        'CXXFLAGS=-O2 -std=c++17 -fexceptions', 'all')
    run(sdcc / 'sdas/asz80', *make, 'CFLAGS=-O2 $(CPPFLAGS)', 'all')
    run(sdcc / 'sdas/linksrc', *make, 'CFLAGS=-O2 -DINDEXLIB -DUNIX -I.', 'sdcc-ldz80')
    # The Makefile copies the multi-target executable, not its Wasm companion.
    shutil.copyfile(sdcc / 'bin/sdld.wasm', sdcc / 'bin/sdldz80.wasm')
    run(mcpp, './configure', 'CFLAGS=-O2 -std=gnu17')
    sources = 'main directive eval expand mbchar preproc support system'.split()
    run(mcpp, 'emcc', '-std=gnu17', '-DHAVE_CONFIG_H', '-Isrc', *(f'src/{s}.c' for s in sources),
        *FLAGS.split(), '-o', 'mcpp.mjs')


def install(root, out):
    sdcc, mcpp = root / 'sdcc', root / 'mcpp'
    lib = root / 'libraries/usr/share/sdcc'
    out.mkdir(parents=True, exist_ok=True)
    for path in [sdcc / 'src/sdcc', sdcc / 'bin/sdasz80', sdcc / 'bin/sdldz80', mcpp / 'mcpp']:
        # 6.0.12 wraps even a synchronous, no-preload Worker build in async functions.
        # Each invocation gets a fresh instance of the already compiled WebAssembly.Module.
        code = patched(path.with_suffix('.mjs'), {
            'async function Module(': 'function Module(',
            'async function run(': 'function run(',
            'await run();': 'run();',
            'await resolveRunDependencies()': 'abort("unexpected async dependency")',
            'new WebAssembly.Module(binary)': 'wasmBinary',
        })
        (out / f'{path.name}.mjs').write_text(code)
        shutil.copyfile(path.with_suffix('.wasm'), out / f'{path.name}.wasm')
    for path in (lib / 'include/string.h', lib / 'lib/z80/z80.lib'):
        shutil.copyfile(path, out / path.name)

    # Keep the corresponding sources and instructions with the published tools.
    sources = out / 'sources'
    sources.mkdir(exist_ok=True)
    for name in FILES:
        if not name.endswith('.deb'):
            shutil.copyfile(root / name, sources / name)
    for name in ('index.js', 'index.d.ts', 'build.py', 'selection.hpp', 'README.md', 'sdcc.test.mjs'):
        shutil.copyfile(HERE / name, sources / name)
    em = Path(shutil.which('emcc')).resolve().parent
    notices = [sdcc / 'debian/copyright', sdcc / 'COPYING', sdcc / 'sdas/COPYING3',
               Path('/usr/share/common-licenses/LGPL-2.1'), mcpp / 'LICENSE', em / 'LICENSE',
               em / 'system/lib/libc/musl/COPYRIGHT', em / 'system/lib/libcxx/LICENSE.TXT',
               em / 'system/lib/libcxxabi/LICENSE.TXT']
    (out / 'LICENSES.txt').write_text('Sources and Worker modifications: sources/README.md\n\n' + '\n\n'.join(
        f'=== {path.relative_to(root) if path.is_relative_to(root) else path.name} ===\n{path.read_text()}'
        for path in notices))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archives', type=Path, help='Use a local copy of the pinned Debian files')
    parser.add_argument('--boost', type=Path, default=Path('/usr/include/boost'))
    parser.add_argument('--output', type=Path, default=HERE.parent / 'public/runtime/sdcc')
    args = parser.parse_args()
    os.environ.update(LC_ALL='C', BINARYEN_CORES='2', EMCC_CORES='2')
    if '6.0.12 (5488e0871d46d19a3209988190fa6a653126256f)' not in subprocess.check_output(
            ['emcc', '--version'], text=True):
        raise ValueError('Use emsdk 6.0.12')
    with tempfile.TemporaryDirectory(prefix='web-sdcc-') as tmp:
        root = Path(tmp)
        prepare(root, args.archives)
        compile_tools(root, args.boost)
        install(root, args.output)


if __name__ == '__main__':
    main()

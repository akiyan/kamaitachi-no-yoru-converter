"""Use the worker's SDCC tools while keeping the CLI builders' layout and link checks."""
from types import SimpleNamespace

import gg_rom
import msx_rom
from pyodide.ffi import to_js
import sdcc_js


def tool(name):
    if name not in ('sdcc', 'sdasz80'):
        raise ValueError(f'Unsupported Z80 tool: {name}')
    return name


def run(argv, *, check):
    # The worker passes Pyodide.FS to the compiler and throws on nonzero exit.
    if not check:
        raise ValueError('Z80 tool failures must stop the build')
    sdcc_js.run(to_js(argv))


def install():
    # Replace only these module bindings, not subprocess.run or shutil.which globally.
    for builder in (gg_rom, msx_rom):
        builder.tool = tool
        builder.subprocess = SimpleNamespace(run=run)

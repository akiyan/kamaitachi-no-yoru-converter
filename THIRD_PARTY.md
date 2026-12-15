# License scope and third-party notices

The original converter (including the browser version), runtime, extraction tools and orchestration code by akiyan are licensed under the [GNU General Public License, version 3 only](LICENSE) (`GPL-3.0-only`). This grant does not cover input game ROMs, extracted game data, generated game assets, or user-selected music.

Earlier versions distributed under MIT remain available under those terms. The [browser license notice](web/public/licenses/converter-GPL-3.0-only.txt) preserves the original MIT notice after the GPL text. Third-party components retain their own terms.

- SGDK v2.11 is a separate dependency. Its MIT notice is preserved in licenses/SGDK-MIT.txt, including for the SGDK-derived ROM header and build scaffolding. SGDK bundled components retain their individual notices.
- The GCC runtime has its own license and exception; licenses/GCC-RUNTIME-EXCEPTION.txt preserves the exception text. Compiler/toolchain dependencies are installed separately.
- BlastEM (akiyan/blastem, akiyan branch) is a separate GPLv3-or-later verification dependency, including its MCP server under mcp/ (MIT) and vendored yyjson (MIT). See licenses/GPL-3.0.txt; the upstream fork's separate dedication is preserved in licenses/BlastEM-fork.txt. Neither the emulator, its MCP server, nor their binaries are included in the converter source package.
- SDCC builds the Game Gear runtime and is installed separately. The runtime currently links no SDCC library code; if SDCC's Z80 library routines are linked into a ROM, they keep SDCC's library license and its linking exception.
- MesenCE (akiyan/MesenCE, akiyan branch) is a separate GPLv3 verification dependency for Game Gear builds and for observing the SFC source. Neither the emulator nor its binaries are included in the converter source package.
- mml2vgm (kuma4649/mml2vgm) is a separate GPLv3 build dependency: its console compiler (mvcx64) turns the MML this converter writes into VGM and XGM2 data for the Mega Drive's and Game Gear's songs. setup-mml2vgm-linux.sh clones and builds the revision pinned in data/audio/early-solution-music.json into vendor/, which is not part of this source package; see licenses/GPL-3.0.txt. Before building it applies converter/common/mml2vgm-xgm2-pcm.patch (a console switch for mml2vgm's forceXGM2PCMMode), a change to mml2vgm distributed under the GPL-3.0 like mml2vgm itself. The compiler is run as a separate program and no part of it is linked into a generated ROM.
- ffmpeg, Python, numpy, Pillow, and mml2vgm are separate runtime/build dependencies. They are not included in this source package and retain their own licenses. Keep their upstream notices when redistributing them.
- No music data is downloaded or included: every song is converted from the user's own ROM (the fan-made MIDI files this repository used to fetch were retired on 2026-11-29).

This inventory records the current packaging boundary. No public release or distribution of game or music data is authorized by these license files.

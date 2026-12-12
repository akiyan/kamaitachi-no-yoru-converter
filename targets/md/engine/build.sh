#!/usr/bin/env bash
# Mega Drive engine build for the converter (Linux).
#
# Called by converter/md/build_rom.py inside a fresh workspace. Every input is
# produced from the user's SFC ROM by the conversion pipeline:
#   PORT_IR      resolved route JSON (source/route/route.json)
#   PORT_ASSETS  converted assets (backgrounds, silhouettes, font, audio, title)
# Requirements: marsdev m68k-elf GCC 13.1.0 ($HOME/toolchains/mars or MARSDEV),
# a JRE for rescomp, and SGDK v2.11 in vendor/sgdk (scripts/setup-sgdk-linux.sh).
# Do not use the apt m68k-linux-gnu toolchain: GCC 13.3 miscompiles revealOne
# in novel.c at -O2 and breaks line-break handling.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export GDK="${ROOT}/vendor/sgdk"
cd "${ROOT}"

if [ -z "${PORT_IR:-}" ] || [ -z "${PORT_ASSETS:-}" ]; then
  echo "error: PORT_IR and PORT_ASSETS are required; run convert.py instead." >&2
  exit 1
fi
for f in manifest.json back_tiles.bin back_maps.bin back_lens.bin back_img.c back_img.h effect_img.c effect_img.h \
         silhouettes.json silhouette_masks.bin silhouette_img.c silhouette_img.h \
         font/kamaitachi_rom_font.bdf font/kamaitachi_font_metadata.json font/ui-glyphs.json; do
  if [ ! -f "${PORT_ASSETS}/${f}" ]; then
    echo "error: converted asset is missing: ${PORT_ASSETS}/${f}" >&2
    exit 1
  fi
done

mkdir -p out assets/font/charmap
cp "${PORT_ASSETS}/font/kamaitachi_rom_font.bdf" assets/font/
cp "${PORT_ASSETS}/font/kamaitachi_font_metadata.json" assets/font/
cp "${PORT_ASSETS}/font/ui-glyphs.json" assets/font/charmap/kamaitachi_charmap_full.json
# Background tiles, maps and silhouette masks go to the mapper pages (scripts/rom_banks.py,
# run by compile_port.py): out/banks.bin follows the linked image in converter/md/build_rom.py.
cp "${PORT_ASSETS}/back_img.c" src/back_img.c
cp "${PORT_ASSETS}/back_img.h" src/back_img.h
cp "${PORT_ASSETS}/effect_img.c" src/effect_img.c
cp "${PORT_ASSETS}/effect_img.h" src/effect_img.h
cp "${PORT_ASSETS}/silhouette_img.c" src/silhouette_img.c
cp "${PORT_ASSETS}/silhouette_img.h" src/silhouette_img.h

USED_GLYPHS="out/used_glyphs.txt"
port_args=(--backgrounds "${PORT_ASSETS}/manifest.json" --silhouettes "${PORT_ASSETS}/silhouettes.json")
if [ -f "${PORT_ASSETS}/audio.json" ]; then port_args+=(--audio "${PORT_ASSETS}/audio.json"); fi
if [ -n "${PORT_TITLE_ART:-}" ]; then port_args+=(--title-art "${PORT_TITLE_ART}"); fi
if [ -f "${PORT_ASSETS}/title/title.json" ] && [ "${PORT_NO_TITLE:-0}" != "1" ]; then
  port_args+=(--title-source "${PORT_ASSETS}/title")
fi
if [ -f "${PORT_ASSETS}/profile/profile.json" ]; then port_args+=(--profile "${PORT_ASSETS}/profile/profile.json"); fi
if [ -f "${PORT_ASSETS}/credits/staff-roll.json" ]; then port_args+=(--credits "${PORT_ASSETS}/credits/staff-roll.json"); fi
if [ -f "${PORT_ASSETS}/logo/logo_data.h" ] && [ "${PORT_NO_TITLE:-0}" != "1" ]; then port_args+=(--logo "${PORT_ASSETS}/logo"); fi
if [ "${PORT_TEST_PREFIX:-0}" = "1" ]; then port_args+=(--prepend-test-page); fi
python3 scripts/compile_port.py "${PORT_IR}" src/script.h "${USED_GLYPHS}" "${port_args[@]}"

# VGM→XGM2 変換（rescomp の XGM2 プラグイン）を毎ビルド必ず行う。res/*.res を touch して
# rescomp の再実行を強制する（インクリメンタルビルドで VGM 更新が取りこぼされるのを防ぐ）。
touch res/*.res

if [ ! -d "${GDK}" ]; then
  echo "error: ${GDK} がありません。./scripts/setup-sgdk-linux.sh を実行してください。" >&2
  exit 1
fi

if [ "$(uname -s)" != "Linux" ]; then
  echo "error: このビルドは Linux 専用です（検出: $(uname -s)）。" >&2
  exit 1
fi

# Linux: ベアメタル 68000 用 m68k-elf ツールチェーンでビルドする。
#
# ※ apt の m68k-linux-gnu（Linux/glibc 向け）は使わない。gcc 13.3 で -O2 以上のとき
#    novel.c の revealOne を誤コンパイルし、禁則処理（ぶら下げ）が壊れる。
#    正道の m68k-elf では再現しない。
#
# m68k-elf は marsdev 等のプレビルトを使う。既定で $HOME/toolchains/mars を見るが、
# MARSDEV で場所を、PREFIX で接頭辞を上書き可。
MARSDEV="${MARSDEV:-$HOME/toolchains/mars}"
if [ -d "${MARSDEV}/m68k-elf/bin" ]; then
  export PATH="${MARSDEV}/m68k-elf/bin:${GDK}/bin:${PATH}"
else
  export PATH="${GDK}/bin:${PATH}"
fi
PREFIX="${PREFIX:-m68k-elf-}"
if ! command -v "${PREFIX}gcc" >/dev/null 2>&1; then
  echo "error: ${PREFIX}gcc が見つかりません。" >&2
  echo "  m68k-elf ツールチェーン（marsdev 等）を用意し、MARSDEV で場所を指定してください。" >&2
  echo "  例: marsdev を \$HOME/toolchains/mars に展開（m68k-elf/bin/ が含まれること）。" >&2
  exit 1
fi
# rescomp の XGM プラグインはネイティブ xgmtool を ${GDK}/bin/xgmtool として実行する。
# SGDK 同梱は Windows 版（xgmtool.exe）のみなので、marsdev のネイティブ版を冪等コピーする
# （vendor/sgdk は .gitignore 管理外のため、コミットされる本スクリプトで毎ビルド用意する）。
if [ ! -x "${GDK}/bin/xgmtool" ] && [ -x "${MARSDEV}/m68k-elf/bin/xgmtool" ]; then
  cp "${MARSDEV}/m68k-elf/bin/xgmtool" "${GDK}/bin/xgmtool" && chmod +x "${GDK}/bin/xgmtool"
fi
# LTO を無効化する（冪等パッチ）。marsdev(m68k-elf 13.1.0) の LTO バイトコードは
# SGDK 同梱 libmd.a(13.2.0) と版が違いリンクできない。vendor/sgdk は .gitignore 管理外で
# setup により上書きされ得るため、コミットされる本スクリプトから毎ビルド適用する。
MK="${GDK}/makefile.gen"
if [ -f "${MK}" ]; then
  sed -i -e 's/ -flto=auto//g' -e 's/ -ffat-lto-objects//g' \
         -e 's/ -fuse-linker-plugin//g' -e 's/ -flto\b//g' "${MK}"
  # リンク行（md.ld を含む）に LTO/プラグイン無効化を一度だけ付与
  grep -q -- '-fno-use-linker-plugin' "${MK}" || \
    sed -i '/md\.ld/ s/-m68000 -B/-m68000 -fno-lto -fno-use-linker-plugin -B/' "${MK}"
fi
EXTRA="-std=gnu11 -DPORT_SOURCE_GLYPHS"
case "${PORT_MD_MAPPER:-sega}" in
  sega) ;;
  everdrive-ssf) EXTRA="${EXTRA} -DPORT_EVERDRIVE_SSF" ;;
  *) echo "error: unknown MD mapper: ${PORT_MD_MAPPER}" >&2; exit 1 ;;
esac
# PORT_BG_GALLERY=FRAMES: the check build that shows every background in turn (build_rom.py --gallery).
if [ -n "${PORT_BG_GALLERY:-}" ]; then
  EXTRA="${EXTRA} -DPORT_BG_GALLERY=${PORT_BG_GALLERY} -DPORT_BG_GALLERY_START=${PORT_BG_GALLERY_START:-60}"
fi
# TFB_SPRITE=1 で textfb をスプライト格子で描画（実験中。既定は BG_A 面描画）。
if [ "${TFB_SPRITE:-0}" = "1" ]; then
  EXTRA="${EXTRA} -DTFB_SPRITE"
  touch src/main.c src/textfb.c
  echo "TFB_SPRITE build: textfb をスプライト格子で描画します"
fi
# Materialize resource headers before parallel C compilation. Otherwise a copied stale
# resources.h can bake the previous font size into bounds checks on a fresh build.
resource_targets=()
for resource_file in res/*.res; do resource_targets+=("${resource_file%.res}.rs"); done
make GDK="${GDK}" PREFIX="${PREFIX}" "${resource_targets[@]}"

# libgcc は SGDK 同梱の 68000 版を system -lgcc より先にリンク（32bit 乗除算の 68000 安全版）。
make GDK="${GDK}" PREFIX="${PREFIX}" \
  EXTRA_FLAGS="${EXTRA}" \
  LIBGCC="${GDK}/lib/libgcc.a -lgcc" "$@"

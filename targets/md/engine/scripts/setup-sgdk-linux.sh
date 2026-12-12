#!/usr/bin/env bash
# メガドライブ版ランタイム — Linux 向け SGDK ネイティブビルド環境セットアップ（一度だけ実行）
#
# やること:
#   1. m68k-elf ツールチェーン（marsdev プレビルト）と JRE の存在確認・apt 導入
#   2. SGDK 2.11 を vendor/sgdk に clone（gitignore 済み・マシンごとに用意）
#   3. ホストツール（bintos / convsym / sjasm）を Linux ネイティブビルドして bin へ
#   4. ネイティブ xgmtool（rescomp の XGM プラグイン用）を marsdev から bin へコピー
#   5. libmd.a をローカルツールチェーンで再ビルド（プリビルトは LTO バージョン不一致）
#
# 完了後はリポジトリ直下の convert.py で ROM を生成できる。
#
# ※ ツールチェーンは **m68k-elf**（ベアメタル 68000 の正道）を使う。apt の m68k-linux-gnu は
#    使わない（gcc 13.3 が -O2 以上で novel.c の revealOne を誤コンパイルし禁則処理が壊れる）。
#    m68k-elf は apt に無いため marsdev のプレビルトを使う。既定で $HOME/toolchains/mars を
#    見るが、MARSDEV で場所、PREFIX で接頭辞を上書き可。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GDK="${ROOT}/vendor/sgdk"
# SGDK 2.11 のフォーク（akiyan/SGDK の akiyan ブランチ）を使う。上流の xgm2tool は、他のツールが書いた
# XGM ファイルのループ点を読み落とす（VGM から変換したときしかループ開始印を作らない）ため、mml2vgm の
# XGM2 で作った曲が1回で止まる。その点と、効果音の符号化 PCM を足したフォーク（akiyan/SGDK-ops に記録）。
# ブランチの先端ではなく、engine/sgdk.json に固定した revision を取り出す（2026-12-12。ブランチが進むと
# 同じ converter でも ROM が変わるため）。converter の build_rom.py は vendor/sgdk がその revision でなければ止まる。
# 固定を動かすときは sgdk.json の revision を書き換えて、このスクリプトを再び実行する。
read -r PIN_REPO PIN_REVISION <<EOF
$(python3 -c "
import json, sys
entry = json.load(open(sys.argv[1]))
print(entry['repository'], entry['revision'])
" "${ROOT}/sgdk.json")
EOF
SGDK_REPO="${SGDK_REPO:-${PIN_REPO}}"
SGDK_REVISION="${SGDK_REVISION:-${PIN_REVISION}}"
MARSDEV="${MARSDEV:-$HOME/toolchains/mars}"
PREFIX="${PREFIX:-m68k-elf-}"
TC_BIN="${MARSDEV}/m68k-elf/bin"

echo "==> 1/5 m68k-elf ツールチェーン（marsdev）確認"
if [ ! -x "${TC_BIN}/${PREFIX}gcc" ] && ! command -v "${PREFIX}gcc" >/dev/null 2>&1; then
  echo "error: ${PREFIX}gcc が見つかりません（${TC_BIN} も PATH も）。" >&2
  echo "  marsdev の Linux x86_64 プレビルトを次のように展開してください:" >&2
  echo "    mkdir -p \"\$HOME/toolchains\"" >&2
  echo "    tar xf marsdev-*-linux-x86_64.tar.xz -C \"\$HOME/toolchains\"" >&2
  echo "    test -x \"${TC_BIN}/${PREFIX}gcc\"" >&2
  echo "  別の場所に置く場合は MARSDEV=/path/to/mars を指定して再実行してください。" >&2
  exit 1
fi
export PATH="${TC_BIN}:${PATH}"
echo "    OK: $("${PREFIX}gcc" --version | head -1)"

echo "==> 2/5 JRE / ビルド用パッケージ確認（rescomp 用 java ほか）"
need_pkgs=()
command -v java >/dev/null 2>&1 || need_pkgs+=(default-jre-headless)
command -v make >/dev/null 2>&1 || need_pkgs+=(build-essential)
command -v git  >/dev/null 2>&1 || need_pkgs+=(git)
if [ "${#need_pkgs[@]}" -gt 0 ]; then
  echo "    apt install: ${need_pkgs[*]}"
  sudo apt-get update
  sudo apt-get install -y "${need_pkgs[@]}"
else
  echo "    OK（java / make / git は導入済み）"
fi

echo "==> 3/5 SGDK ${SGDK_REVISION:0:7}（${SGDK_REPO}）を ${GDK} に用意"
if [ ! -f "${GDK}/makefile.gen" ]; then
  git init -q "${GDK}"
  git -C "${GDK}" remote add origin "${SGDK_REPO}"
fi
# 既にある clone も、固定した revision へ切り替える（手元で作り直した lib/libmd.a のように、
# そのコミットが触れないファイルの変更は残る。触れるファイルに手元の変更があれば git が止める）。
# libmd.a は下の 5/5 で作り直す。
if [ "$(git -C "${GDK}" rev-parse -q --verify HEAD 2>/dev/null || true)" != "${SGDK_REVISION}" ]; then
  if ! git -C "${GDK}" fetch -q --depth 1 "${SGDK_REPO}" "${SGDK_REVISION}" \
      || ! git -C "${GDK}" checkout -q --detach FETCH_HEAD; then
    echo "error: ${GDK} を ${SGDK_REVISION:0:7} にできません。手元の変更を確かめるか、消してから再実行してください。" >&2
    exit 1
  fi
fi
test "$(git -C "${GDK}" rev-parse HEAD)" = "${SGDK_REVISION}" || {
  echo "error: ${GDK} が ${SGDK_REVISION:0:7} になっていません。" >&2
  exit 1
}
echo "    OK: $(git -C "${GDK}" log --oneline -1)"

echo "==> 4/5 ホストツール（bintos / convsym / sjasm）をネイティブビルド + xgmtool 配置"
cc -O2 -o "${GDK}/bin/bintos" "${GDK}/tools/bintos/src/bintos.c"
make -C "${GDK}/tools/convsym" >/dev/null
cp "${GDK}/tools/convsym/build/convsym" "${GDK}/bin/convsym"
make -C "${GDK}/tools/sjasm/src" >/dev/null
cp "${GDK}/tools/sjasm/src/sjasm" "${GDK}/bin/sjasm"
# rescomp の XGM プラグインはネイティブ xgmtool を要する（SGDK 同梱は Windows 版 xgmtool.exe のみ）。
# marsdev のネイティブ版をコピーする（build.sh も毎ビルド冪等コピーするが初回はここで用意）。
if [ -x "${TC_BIN}/xgmtool" ]; then
  cp "${TC_BIN}/xgmtool" "${GDK}/bin/xgmtool" && chmod +x "${GDK}/bin/xgmtool"
fi
for t in bintos convsym sjasm xgmtool; do
  test -x "${GDK}/bin/${t}" || { echo "error: ${t} の用意に失敗" >&2; exit 1; }
done
echo "    OK: bintos / convsym / sjasm / xgmtool"

echo "==> 5/5 libmd.a をローカル m68k-elf ツールチェーンで再ビルド"
export PATH="${GDK}/bin:${PATH}"
# 前のオブジェクトを消してから作る。makelib.gen は変わったソースの分しか作り直さないので、別のツールチェーンや
# 版で作ったオブジェクトが残ると混ざる（2026-12-09、XGM2 を更新した clone で、新旧が混ざった libmd.a の ROM が
# しおりからの再開で落ちた。消して作り直すと、新しく clone したものと同じ ROM になった）。
make -C "${GDK}" -f makelib.gen GDK="${GDK}" cleanrelease >/dev/null
make -C "${GDK}" -f makelib.gen GDK="${GDK}" \
  PREFIX="${PREFIX}" EXTRA_FLAGS="-std=gnu11" >/dev/null
test -f "${GDK}/lib/libmd.a" || { echo "error: libmd.a のビルドに失敗" >&2; exit 1; }
echo "    OK: ${GDK}/lib/libmd.a"

echo
echo "完了。'./build.sh' で out/rom.bin をビルドできます。"

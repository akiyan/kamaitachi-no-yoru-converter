#!/usr/bin/env bash
# 曲のコンパイラ（mml2vgm の mvcx64）を、対応表に固定した revision でビルドする（一度だけ実行）
#
# MD版・GG版の曲は SFC ROM の曲データから mml2vgm の MML を書いてコンパイルする。曲ごとの音量・音色・
# パートは、ある1つのビルドの出力に対して耳と測定で合わせてあるので、revision を
# data/audio/early-solution-music.json の mml2vgm.revision に固定している（midi2vgm と同じ扱い）。
# このスクリプトはその revision を vendor/mml2vgm に clone/fetch して checkout し、mvcx64 をビルドして
# vendor/mml2vgm-bin/ に置き、同じ場所に REVISION を書く。変換は REVISION を読んで、別の revision なら止まる。
# ビルドの前に converter/common/mml2vgm-xgm2-pcm.patch を当てる（コンソール版に forceXGM2PCMMode の `-p+` を足す。
# これが無いと XGM2 の出力から PCM の再生命令がすべて落ち、MD版の曲の打楽器が鳴らない。akiyan/kamaitachi-ops#90）。
# REVISION の2行目にパッチの SHA-256 を書き、変換はそれも確かめる。
#
# 必要なもの: git と .NET SDK（dotnet）。mml2vgm は GPL-3.0。
# 固定を動かすときは、曲の音量を測り直して合わせ直す（docs/music.md）。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TABLE="${ROOT}/data/audio/early-solution-music.json"
CHECKOUT="${ROOT}/vendor/mml2vgm"
OUT="${ROOT}/vendor/mml2vgm-bin"
PATCH="${ROOT}/converter/common/mml2vgm-xgm2-pcm.patch"

read -r REPO REVISION <<EOF
$(python3 -c "
import json, sys
entry = json.load(open(sys.argv[1]))['mml2vgm']
print(entry['repository'], entry['revision'])
" "${TABLE}")
EOF

echo "==> 1/3 mml2vgm ${REVISION:0:7} を取得（${REPO}）"
if [ ! -d "${CHECKOUT}/.git" ]; then
  mkdir -p "$(dirname "${CHECKOUT}")"
  git clone "${REPO}" "${CHECKOUT}"
fi
if ! git -C "${CHECKOUT}" cat-file -e "${REVISION}^{commit}" 2>/dev/null; then
  git -C "${CHECKOUT}" fetch origin
fi
git -C "${CHECKOUT}" checkout --detach "${REVISION}"
# 前のビルドで当てたパッチは checkout で戻らないので、いったん戻してから当て直す。
git -C "${CHECKOUT}" checkout -- mml2vgm/mvcx64/mvc.cs
git -C "${CHECKOUT}" apply "${PATCH}"

echo "==> 2/3 mvcx64 をビルド（.NET SDK）"
command -v dotnet >/dev/null 2>&1 || {
  echo "error: dotnet が見つかりません。.NET SDK を入れてください。" >&2
  exit 1
}
DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 \
  dotnet build "${CHECKOUT}/mml2vgm/mvcx64/mvcx64.csproj" -c Release -o "${OUT}"

echo "==> 3/3 revision を記録"
test -f "${OUT}/mvcx64" || {
  echo "error: ${OUT}/mvcx64 ができていません。" >&2
  exit 1
}
chmod +x "${OUT}/mvcx64"
printf '%s\npatch %s\n' "${REVISION}" "$(sha256sum "${PATCH}" | cut -d' ' -f1)" > "${OUT}/REVISION"

echo "完了: ${OUT}/mvcx64（${REVISION:0:7}）"
echo "convert.py はこれを既定で使う。別の場所のものを使うときは --mml2vgm か \$MML2VGM を渡す。"

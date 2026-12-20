# ブラウザ用の XGM2 圧縮

`xgc.py` の `pack_xgm2(data: bytes) -> bytes` は mml2vgm の非圧縮・単曲の
XGM2 を受け取り、MD 本編で rescomp が埋め込む XGC を返す。Pyodide の標準
ライブラリだけを使い、ファイルの読み書きや通信はしない。入力のマルチトラック、
圧縮済みデータ、壊れたループ位置などは `ValueError` とする。

移植元は [SGDK フォークの xgm2tool](https://github.com/akiyan/SGDK/tree/cba52b10fd3f7094923962ac8f386116bd35f088/tools/xgm2tool)。
符号付き PCM はそのまま保ち、FM と PSG のループ点はそれぞれ圧縮後のオフセットに
書き換える。GD3 があればフレーム数とループ長を含む XD3 に変換する。
MIT ライセンスの表示は配布対象の `xgc.py` に含めた。

## Java 版と照合する（開発時のみ）

リポジトリ直下で `./setup-sgdk-linux.sh` により固定版を用意してから実行する。
Java が PATH にない場合は環境変数 `JAVA` に実行ファイルの絶対パスを指定する。

```sh
python3 -m unittest web.xgm2.test_xgc
```

合成した XGM2 を固定版の `bin/xgm2tool.jar` に与え、出力をバイト単位で比較する。
ROM や実際の曲は不要。`targets/md/engine/sgdk.json` の revision を進めるときは、
この照合に加えてローカルで本編の全曲についても一致を確認する。

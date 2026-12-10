#!/usr/bin/env python3
"""複数のフルカラー画像 → それぞれ 4 パレット（PAL0..3, 最大58色）の MD 背景に変換し、
シーン切替で差し替えられるよう 1 つの blob＋テーブルにまとめる。

各画像: MD の「8x8 タイルごとに 1 パレット」制約を目的関数に入れ、タイルごとの
パレット割当と各パレットの色を反復最適化する。PAL0 は本文と共有するため
index0/13/14/15 を予約し、背景には index1..12 だけを使う。PAL1..3 は index1..15
（index0 は未使用）を使う。画像ごとに明るさ補正(darken)も指定。

出力:
  res/back_tiles.bin   全画像のタイルを連結（CPU 焼き込み前提で各セル固有）
  src/back_img.c/.h    back_map[N][BACK_W * BACK_H], back_pal[N][4][16], back_numtiles[N],
                       back_tileoffset[N], BACK_MAXTILES, BACK_IMAGES
"""
import sys
import os
import pickle
import numpy as np
from PIL import Image

# 各画像は dict で指定。path=元画像, darken=明るさ倍率（明るい写真は <1、夜景は 1.0）,
# sky は過去の空ランプ固定用パラメータ。現在は互換のため受け取るだけで、量子化は
# 全画面を 8x8 タイル制約込みで最適化する。
# name 省略時はファイル名。表示順（= 配列 index = シーン順 = .snv の BG 名）。
#
# 「_S」素材（sil にシルエット予約色のリストを指定）: 背景は PAL0..3 を使うが、各パレットに nsil 色を
#   シルエット焼き込み用に予約し、背景画像は残りで量子化する。PAL0 は本文用の index13..15 を
#   固定するため、シルエット予約色は index(13-nsil)..12 に置く。PAL1..3 は従来通り末尾 index(16-nsil)..15。
#   予約色は全パレットに同じく置くので、どの背景タイルにもシルエット色を焼き込める。焼き込み色は
#   合成先の背景画素の輝度に応じて main.c が予約色の中から選ぶ（暗い背景→暗い色／明るい背景→明るい色）。
#   _S 素材自体にシルエット画像は焼かない（パレットを予約しただけ）。同じ写真を別 name で複数登録できる。
#
# シルエット予約色（少し紫よりの青。明度差は小さめ＝明るい方を暗い方へ寄せた）。dark→light の順。
SIL_PAL2 = [(40, 24, 140), (64, 44, 168)]                  # 2 色タイプ
SIL_PAL3 = [(0, 0, 73), (36, 36, 73), (73, 73, 109)]   # 3 色タイプ。市松に焼く暗い紫灰色（MD 0-0-2, 1-1-2, 2-2-3）

# シナリオごとの背景定義。`python genback.py <scenario>` で選び、
# 生成物（back_img.c/.h, back_tiles.bin）は story/<scenario>/gen/ に書き出す
# （シナリオごとに分離。build.sh がビルド時に src/・res/ の固定名へコピーする）。
SCENARIOS = {
    "org": [
        {"path": "story/org/art/bg_skilift.jpg", "darken": 0.92, "sky": 10, "name": "bg_skilift"},  # 0 ゲレンデ
        {"path": "story/org/art/bg_pension.jpg", "darken": 0.92, "sky": 0,  "name": "bg_pension"},  # 1 ペンション外観
        {"path": "story/org/art/bg_lounge.jpg",  "darken": 1.00, "sky": 0,  "name": "bg_lounge"},   # 2 受付・黒電話
        {"path": "story/org/art/bg_sofa.jpg",    "darken": 0.80, "sky": 0,  "name": "bg_sofa"},     # 3 談話室・ソファ
        {"path": "story/org/art/bg_stairs.jpg",  "darken": 1.00, "sky": 0,  "name": "bg_stairs"},   # 4 ロフトの階段
        {"path": "story/org/art/bg_lounge.jpg",  "darken": 1.00, "sky": 0,  # 5 受付（シルエット用 _S, 3 色）
         "name": "bg_lounge_S", "sil": SIL_PAL3},
    ],
    "sfc": [
        {"path": "story/sfc/art/bg_ski.png",          "darken": 1.00, "sky": 0, "name": "bg_ski"},
        {"path": "story/sfc/art/bg_ski_cloudy.png",   "darken": 1.00, "sky": 0, "name": "bg_ski_cloudy"},
        {"path": "story/sfc/art/bg_pension.png",      "darken": 1.00, "sky": 0, "name": "bg_pension"},
        {"path": "story/sfc/art/bg_front.png",        "darken": 1.00, "sky": 0, "name": "bg_front"},
        {"path": "story/sfc/art/bg_front_side.png",   "darken": 1.00, "sky": 0, "name": "bg_front_side"},
        {"path": "story/sfc/art/bg_front_side.png",   "darken": 1.00, "sky": 0,   # フロント横（シルエット用 _S）
         "name": "bg_front_side_S", "sil": SIL_PAL3},
        {"path": "story/sfc/art/bg_front_angle.png",  "darken": 1.00, "sky": 0, "name": "bg_front_angle"},
        {"path": "story/sfc/art/bg_front_angle.png",  "darken": 1.00, "sky": 0,   # 撮影アングル（シルエット用 _S）
         "name": "bg_front_angle_S", "sil": SIL_PAL3},
        {"path": "story/sfc/art/bg_entrance.png",     "darken": 1.00, "sky": 0, "name": "bg_entrance"},
        {"path": "story/sfc/art/bg_entrance.png",     "darken": 1.00, "sky": 0,   # 玄関（シルエット用 _S）
         "name": "bg_entrance_S", "sil": SIL_PAL3},
        {"path": "story/sfc/art/bg_lobby_window.png", "darken": 1.00, "sky": 0, "name": "bg_lobby_window"},
        {"path": "story/sfc/art/bg_sofa.png",         "darken": 1.00, "sky": 0, "name": "bg_sofa"},
        {"path": "story/sfc/art/bg_sofa.png",         "darken": 1.00, "sky": 0,   # 談話室（シルエット焼き込み用 _S, 3 色）
         "name": "bg_sofa_S", "sil": SIL_PAL3},
        {"path": "story/sfc/art/bg_stairs.png",       "darken": 1.00, "sky": 0, "name": "bg_stairs"},
        {"path": "story/sfc/art/bg_stairs.png",       "darken": 1.00, "sky": 0,   # 階段（シルエット用 _S）
         "name": "bg_stairs_S", "sil": SIL_PAL3},
        {"path": "story/sfc/art/bg_car.png",          "darken": 1.00, "sky": 0, "name": "bg_car"},
        {"path": "story/sfc/art/bg_dining_drawing.png", "darken": 1.00, "sky": 0,  # 食堂（引き, シルエット用 _S）
         "name": "bg_dining_drawing_S", "sil": SIL_PAL3},
        {"path": "story/sfc/art/bg_dining_table.png",  "darken": 1.00, "sky": 0,   # 食堂テーブル（シルエット用 _S）
         "name": "bg_dining_table_S", "sil": SIL_PAL3},
    ],
    # ペンション・クヌルプ実写（story/knulp/assets の HEIC を 256x224 化したもの）。シルエット無し。
    # 室内は白壁が明るく白文字が埋もれやすいので darken を下げてテキスト域を落とす。
    "knulp": [
        {"path": "story/knulp/art/bg_sign.png",         "darken": 1.00, "sky": 0, "name": "bg_sign"},          # Knulp 看板
        {"path": "story/knulp/art/bg_lobby.png",        "darken": 1.00, "sky": 0, "name": "bg_lobby"},         # ロビー・黒電話
        {"path": "story/knulp/art/bg_lobby_up.png",     "darken": 1.00, "sky": 0, "name": "bg_lobby_up"},      # 吹き抜け見上げ
        {"path": "story/knulp/art/bg_lobby_angle.png",  "darken": 1.00, "sky": 0, "name": "bg_lobby_angle"},   # ロビー別角度
        {"path": "story/knulp/art/bg_dining.png",       "darken": 1.00, "sky": 0, "name": "bg_dining"},        # 食堂（無人）
        {"path": "story/knulp/art/bg_dining_vita.png",  "darken": 1.00, "sky": 0, "name": "bg_dining_vita"},   # 食堂を Vita 越しに
        {"path": "story/knulp/art/bg_vita_title.png",   "darken": 1.00, "sky": 0, "name": "bg_vita_title"},    # Vita タイトル＋ラウンジ
        {"path": "story/knulp/art/bg_lounge.png",       "darken": 1.00, "sky": 0, "name": "bg_lounge"},        # 談話室（人）
        {"path": "story/knulp/art/bg_sofa.png",         "darken": 1.00, "sky": 0, "name": "bg_sofa"},          # 花柄ソファ（無人）
        {"path": "story/knulp/art/bg_lounge_above.png", "darken": 1.00, "sky": 0, "name": "bg_lounge_above"},  # ロフトから見下ろし
        {"path": "story/knulp/art/bg_stairs.png",       "darken": 1.00, "sky": 0, "name": "bg_stairs"},        # ロフト階段
        {"path": "story/knulp/art/bg_corridor.png",     "darken": 1.00, "sky": 0, "name": "bg_corridor"},      # 廊下（明）
        {"path": "story/knulp/art/bg_corridor2.png",    "darken": 1.00, "sky": 0, "name": "bg_corridor2"},     # 廊下（夕）
        {"path": "story/knulp/art/bg_room.png",         "darken": 1.00, "sky": 0, "name": "bg_room"},          # 客室（机）
        {"path": "story/knulp/art/bg_room_beds.png",    "darken": 1.00, "sky": 0, "name": "bg_room_beds"},     # 客室ツインベッド
        {"path": "story/knulp/art/bg_cake_sign.png",    "darken": 1.00, "sky": 0, "name": "bg_cake_sign"},     # 泥んこケーキ看板
        {"path": "story/knulp/art/bg_dinner_dish.png",  "darken": 1.00, "sky": 0, "name": "bg_dinner_dish"},   # メイン料理
        {"path": "story/knulp/art/bg_dinner_group.png", "darken": 1.00, "sky": 0, "name": "bg_dinner_group"},  # 3 人集合
        {"path": "story/knulp/art/bg_dessert.png",      "darken": 1.00, "sky": 0, "name": "bg_dessert"},       # デザート（泥んこケーキ）
        {"path": "story/knulp/art/bg_note.png",         "darken": 1.00, "sky": 0, "name": "bg_note"},          # 中村光一さん直筆ノート
        # --- 追加写真（外観・昼の別アングル・夜の探検・朝食） ---
        {"path": "story/knulp/art/bg_exterior.png",      "darken": 1.00, "sky": 0, "name": "bg_exterior"},      # ペンション外観（夏）
        {"path": "story/knulp/art/bg_lounge2.png",       "darken": 1.00, "sky": 0, "name": "bg_lounge2"},       # 談話室（別アングル・昼）
        {"path": "story/knulp/art/bg_lobby_dining.png",  "darken": 1.00, "sky": 0, "name": "bg_lobby_dining"},  # ロビーの内窓越しにレストランを覗く
        {"path": "story/knulp/art/bg_rabbits.png",       "darken": 1.00, "sky": 0, "name": "bg_rabbits"},       # 三匹のうさぎ置物
        {"path": "story/knulp/art/bg_door_vita.png",     "darken": 1.00, "sky": 0, "name": "bg_door_vita"},     # 客室扉を Vita と見比べ
        {"path": "story/knulp/art/bg_storage.png",       "darken": 1.00, "sky": 0, "name": "bg_storage"},       # 廊下の奥の物置の棚
        {"path": "story/knulp/art/bg_night_stairs.png",  "darken": 1.00, "sky": 0, "name": "bg_night_stairs"},  # 夜・二階から階段
        {"path": "story/knulp/art/bg_night_lounge.png",  "darken": 1.00, "sky": 0, "name": "bg_night_lounge"},  # 夜・談話室見下ろし（人影）
        {"path": "story/knulp/art/bg_night_sofa.png",    "darken": 1.00, "sky": 0, "name": "bg_night_sofa"},    # 夜・ソファ
        {"path": "story/knulp/art/bg_night_lobby.png",   "darken": 1.00, "sky": 0, "name": "bg_night_lobby"},   # 夜・黒電話ロビー
        {"path": "story/knulp/art/bg_night_corridor.png","darken": 1.00, "sky": 0, "name": "bg_night_corridor"},# 夜・廊下（衣類ラック）
        {"path": "story/knulp/art/bg_night_hall.png",    "darken": 1.00, "sky": 0, "name": "bg_night_hall"},    # 夜・廊下（突き当り扉）
        {"path": "story/knulp/art/bg_night_stairs2.png", "darken": 1.00, "sky": 0, "name": "bg_night_stairs2"}, # 夜・階段見下ろし
        {"path": "story/knulp/art/bg_night_door.png",    "darken": 1.00, "sky": 0, "name": "bg_night_door"},    # 夜・扉ノブ接写
        {"path": "story/knulp/art/bg_night_corridor2.png","darken":1.00, "sky": 0, "name": "bg_night_corridor2"},# 夜・廊下（広め）
        {"path": "story/knulp/art/bg_morning_juice.png", "darken": 1.00, "sky": 0, "name": "bg_morning_juice"}, # 朝・ジュースと Vita
        {"path": "story/knulp/art/bg_breakfast.png",     "darken": 1.00, "sky": 0, "name": "bg_breakfast"},     # 朝食プレート
        {"path": "story/knulp/art/bg_owl.png",           "darken": 1.00, "sky": 0, "name": "bg_owl"},           # フクロウの看板（玄関前）
        {"path": "story/knulp/art/bg_shikishi.png",      "darken": 1.00, "sky": 0, "name": "bg_shikishi"},      # 寄せ書きの色紙
        {"path": "story/knulp/art/bg_night_room.png",    "darken": 1.00, "sky": 0, "name": "bg_night_room"},    # 夜の客室（room_beds を夜グレード）
        {"path": "story/knulp/art/bg_note_intro.png",    "darken": 1.00, "sky": 0, "name": "bg_note_intro"},    # ノート1枚目（追加分。2枚目=bg_note=中村光一）
    ],
    "yurakucho": [
        {"path": "story/yurakucho/art/bg_station_sign.jpg",       "darken": 0.90, "sky": 0, "name": "bg_station_sign"},
        {"path": "story/yurakucho/art/bg_station_stairs.jpg",     "darken": 0.90, "sky": 0, "name": "bg_station_stairs"},
        {"path": "story/yurakucho/art/bg_station_entrance.jpg",   "darken": 0.90, "sky": 0, "name": "bg_station_entrance"},
        {"path": "story/yurakucho/art/bg_ticket_gate.jpg",        "darken": 0.90, "sky": 0, "name": "bg_ticket_gate"},
        {"path": "story/yurakucho/art/bg_underpass_walk.jpg",     "darken": 0.90, "sky": 0, "name": "bg_underpass_walk"},
        {"path": "story/yurakucho/art/bg_kotsu_kaikan.jpg",       "darken": 0.90, "sky": 0, "name": "bg_kotsu_kaikan"},
        {"path": "story/yurakucho/art/bg_bar_noren.jpg",          "darken": 0.90, "sky": 0, "name": "bg_bar_noren"},
        {"path": "story/yurakucho/art/bg_sake_counter.jpg",       "darken": 0.90, "sky": 0, "name": "bg_sake_counter"},
        {"path": "story/yurakucho/art/bg_counter_seats.jpg",      "darken": 0.90, "sky": 0, "name": "bg_counter_seats"},
        {"path": "story/yurakucho/art/bg_menu_choice.jpg",        "darken": 0.90, "sky": 0, "name": "bg_menu_choice"},
        {"path": "story/yurakucho/art/bg_menu_closeup.jpg",       "darken": 0.90, "sky": 0, "name": "bg_menu_closeup"},
        {"path": "story/yurakucho/art/bg_bar_interior.jpg",       "darken": 0.90, "sky": 0, "name": "bg_bar_interior"},
        {"path": "story/yurakucho/art/bg_beer_glass.jpg",         "darken": 0.90, "sky": 0, "name": "bg_beer_glass"},
        {"path": "story/yurakucho/art/bg_beer_toast.jpg",         "darken": 0.90, "sky": 0, "name": "bg_beer_toast"},
        {"path": "story/yurakucho/art/bg_food_menu.jpg",          "darken": 0.90, "sky": 0, "name": "bg_food_menu"},
        {"path": "story/yurakucho/art/bg_drink_menu.jpg",         "darken": 0.90, "sky": 0, "name": "bg_drink_menu"},
        {"path": "story/yurakucho/art/bg_beer_pour.jpg",          "darken": 0.90, "sky": 0, "name": "bg_beer_pour"},
        {"path": "story/yurakucho/art/bg_tempura_plate.jpg",      "darken": 0.90, "sky": 0, "name": "bg_tempura_plate"},
        {"path": "story/yurakucho/art/bg_sashimi_plate.jpg",      "darken": 0.90, "sky": 0, "name": "bg_sashimi_plate"},
        {"path": "story/yurakucho/art/bg_sake_cup.jpg",           "darken": 0.90, "sky": 0, "name": "bg_sake_cup"},
        {"path": "story/yurakucho/art/bg_cup_logo.jpg",           "darken": 0.90, "sky": 0, "name": "bg_cup_logo"},
        {"path": "story/yurakucho/art/bg_phone_logo.jpg",         "darken": 0.90, "sky": 0, "name": "bg_phone_logo"},
        {"path": "story/yurakucho/art/bg_potato_chips.jpg",       "darken": 0.90, "sky": 0, "name": "bg_potato_chips"},
        {"path": "story/yurakucho/art/bg_table_payment.jpg",      "darken": 0.90, "sky": 0, "name": "bg_table_payment"},
        {"path": "story/yurakucho/art/bg_noren_close.jpg",        "darken": 0.90, "sky": 0, "name": "bg_noren_close"},
        {"path": "story/yurakucho/art/bg_bar_storefront.jpg",     "darken": 0.90, "sky": 0, "name": "bg_bar_storefront"},
        {"path": "story/yurakucho/art/bg_elevator_hall.jpg",      "darken": 0.90, "sky": 0, "name": "bg_elevator_hall"},
        {"path": "story/yurakucho/art/bg_standing_bar.jpg",       "darken": 0.90, "sky": 0, "name": "bg_standing_bar"},
        {"path": "story/yurakucho/art/bg_seafood_case.jpg",       "darken": 0.90, "sky": 0, "name": "bg_seafood_case"},
        {"path": "story/yurakucho/art/bg_wine_appetizers.jpg",    "darken": 0.90, "sky": 0, "name": "bg_wine_appetizers"},
        {"path": "story/yurakucho/art/bg_deli_case.jpg",          "darken": 0.90, "sky": 0, "name": "bg_deli_case"},
        {"path": "story/yurakucho/art/bg_wine_bar.jpg",           "darken": 0.90, "sky": 0, "name": "bg_wine_bar"},
        {"path": "story/yurakucho/art/bg_wine_glasses.jpg",       "darken": 0.90, "sky": 0, "name": "bg_wine_glasses"},
        {"path": "story/yurakucho/art/bg_clam_marine.jpg",        "darken": 0.90, "sky": 0, "name": "bg_clam_marine"},
        {"path": "story/yurakucho/art/bg_octopus_marine.jpg",     "darken": 0.90, "sky": 0, "name": "bg_octopus_marine"},
        {"path": "story/yurakucho/art/bg_smoked_soup.jpg",        "darken": 0.90, "sky": 0, "name": "bg_smoked_soup"},
        {"path": "story/yurakucho/art/bg_pork_pot.jpg",           "darken": 0.90, "sky": 0, "name": "bg_pork_pot"},
        {"path": "story/yurakucho/art/bg_hanging_pans.jpg",       "darken": 0.90, "sky": 0, "name": "bg_hanging_pans"},
        {"path": "story/yurakucho/art/bg_train_seats.jpg",        "darken": 0.90, "sky": 0, "name": "bg_train_seats"},
        {"path": "story/yurakucho/art/bg_ebisu_sign.jpg",         "darken": 0.90, "sky": 0, "name": "bg_ebisu_sign"},
        {"path": "story/yurakucho/art/bg_station_hall.jpg",       "darken": 0.90, "sky": 0, "name": "bg_station_hall"},
        {"path": "story/yurakucho/art/bg_return_gate.jpg",        "darken": 0.90, "sky": 0, "name": "bg_return_gate"},
        {"path": "story/yurakucho/art/bg_station_concourse.jpg",  "darken": 0.90, "sky": 0, "name": "bg_station_concourse"},
    ],
}
W, H = 256, 224
TW, TH = W // 8, H // 8
NPAL, ITERS = 4, 10
PAL0_BG_COLS = 12
PAL_BG_COLS = 15
TEXT_SHADOW_VDP = 0x0000
TEXT_WHITE_VDP = 0x0EEE
CHOICE_VDP = 0x086C          # 選んだ選択肢のピンク（SFC (222,123,156)、PAL0 index13）
MD_LEVELS = np.array([round(i * 255 / 7) for i in range(8)], dtype=np.int32)
# What the 3-bit levels look like on the console's DAC (BlastEM vdp.c levels[2*v]); the dark
# steps are brighter than the even spacing above. levels="dac" remaps the source through the
# inverse so that a picture's dark tones land between the levels they are shown with.
DAC_LEVELS = np.array([0, 49, 87, 119, 146, 174, 206, 255], dtype=np.float32)
# 既定は "dac"。実機が出す段で色を選ばないと、暗部が段ごと明るく出る（全98枚で輝度誤差の
# 中央値 9.3 → 5.2、明るさの偏り 7.0 → 0.8。docs/backgrounds.md）。
DEFAULT_LEVELS = "dac"


def dac_compensate(arr):
    """Source RGB -> the evenly spaced level scale the quantizer assumes, through the DAC's inverse."""
    return np.interp(arr.astype(np.float32), DAC_LEVELS, MD_LEVELS.astype(np.float32)).round().astype(np.uint8)

def md_color(rgb):
    r, g, b = (int(rgb[0]) >> 5), (int(rgb[1]) >> 5), (int(rgb[2]) >> 5)
    return (b << 9) | (g << 5) | (r << 1)


def snap_md_rgb(rgb):
    """RGB を MD 3bit/chan の表示色へ丸める。誤差評価も最終表示色で行う。"""
    q = np.rint(np.asarray(rgb, dtype=np.float64) * 7.0 / 255.0).clip(0, 7).astype(np.int32)
    return MD_LEVELS[q]


# --- v3-fine 量子化（適応彩度パレット ＋ 32x32 順序ディザ ＋ 疎所ランダム）---
# パレット色は YCbCr の k-means で選ぶが、「元画素が低彩度のときだけ」候補の彩度を罰する
# （適応彩度ペナルティ）。→ グレーグラデは中立段へ寄り、緑/黄など彩度ある被写体は保つ。
# マッピングは最近傍2色の間を 32x32 Bayer で内分。少数派が疎なセルは乱数しきい値へ寄せて格子崩し。
LAM_CHROMA, SAT_THR = 2.2, 24.0       # 適応彩度ペナルティ強度 / 低彩度とみなす閾値
SPAR = 0.16                            # 少数派比率がこの値以下なら乱数寄せ
DITHER_SEED = 12345                    # 再現ビルドのため固定


def ycc_pixels(rgb):
    """画素とパレット色の誤差を測る空間 (Y, Cb, Cr)。RGB の3軸を等しく測ると、暗部の微妙な色みに対して
    「1チャンネルだけ1段上げた色」（MDの1段＝色みが大きく飛ぶ）が最も近くなり、原典にない色の斑点になる。
    輝度と色みを分けて測れば、ディザは輝度を混ぜ、色みは原典どおりに保つ。"""
    return ycc(rgb)


def ycc(rgb):
    rgb = np.asarray(rgb, np.float64)
    R, G, B = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    Y = 0.299 * R + 0.587 * G + 0.114 * B
    return np.stack([Y, B - Y, R - Y], -1)


def ycc_to_rgb_snap(F):
    Y, Cb, Cr = F[:, 0], F[:, 1], F[:, 2]
    R = Y + Cr
    B = Y + Cb
    G = (Y - 0.299 * R - 0.114 * B) / 0.587
    return snap_md_rgb(np.stack([R, G, B], 1).clip(0, 255))


def kmeans_adaptive(pixF, seedF):
    """pixF,(N,3) in YCbCr。低彩度画素ほど候補の彩度を罰して割当（中立寄せ）。平均は素の YCbCr。"""
    C = seedF.copy().astype(np.float64)
    chroma = np.sqrt(pixF[:, 1] ** 2 + pixF[:, 2] ** 2)
    nw = np.clip(1.0 - chroma / SAT_THR, 0.0, 1.0)         # 元が低彩度→1
    for _ in range(8):
        base = ((pixF[:, None, :] - C[None, :, :]) ** 2).sum(2)
        pen = LAM_CHROMA * nw[:, None] * (C[None, :, 1] ** 2 + C[None, :, 2] ** 2)
        lab = (base + pen).argmin(1)
        for i in range(len(C)):
            m = lab == i
            if m.any():
                C[i] = pixF[m].mean(0)
    return C


def _bayer(n):
    if n == 0:
        return np.array([[0]], np.float64)
    m = _bayer(n - 1)
    return np.block([[4 * m, 4 * m + 2], [4 * m + 3, 4 * m + 1]])


BAYER32 = (_bayer(5) + 0.5) / 1024.0   # 32x32, 1024 段のしきい値（0..1）


def quantize_pixels(pix, ncol=PAL_BG_COLS):
    im = Image.frombuffer("RGB", (pix.shape[0], 1), pix.astype("uint8").tobytes(), "raw", "RGB", 0, 1)
    q = im.quantize(colors=ncol, method=Image.MEDIANCUT, dither=Image.Dither.NONE)
    return snap_md_rgb(np.array(q.getpalette()[:ncol * 3], dtype=np.int32).reshape(-1, 3))


def sky_ramp(arr, K):
    """画像上部の『空らしい』画素から K 色のランプを作る（3 パレット共通に使う）。"""
    H0 = arr.shape[0]
    top = arr[:int(H0 * 0.45)].reshape(-1, 3).astype(np.float64)
    lum = top.mean(1)
    sky = top[lum > 95]                       # ケーブル/木などの暗部を除外
    if len(sky) < K * 4:
        sky = top
    R = quantize_pixels(sky.astype(np.uint8), K)
    return R[np.argsort(R.mean(1))]           # 明るさ順


def nearest(pix, pal):
    d = ((pix[:, None, :].astype(np.int32) - pal[None, :, :]) ** 2).sum(2)
    return d.argmin(1), d.min(1).sum()


def unique_rows(a):
    if len(a) == 0:
        return a.reshape(0, 3)
    return np.unique(a.astype(np.int32), axis=0)


def weighted_palette(pix, ncol, seed=None):
    """画素集合から MD 表示色 ncol 色を選ぶ。平均色へ寄せず、実在色から貪欲に代表色を取る。"""
    if len(pix) == 0:
        return np.zeros((ncol, 3), np.int32)

    vals, weights = np.unique(snap_md_rgb(pix), axis=0, return_counts=True)
    vals = vals.astype(np.int32)
    weights = weights.astype(np.float64)
    if len(vals) <= ncol:
        pal = vals
    else:
        centers = []
        if seed is not None and len(seed):
            for c in unique_rows(snap_md_rgb(seed)):
                if any((vals == c).all(1)):
                    centers.append(c)
                if len(centers) == ncol:
                    break
        if not centers:
            centers.append(vals[np.argmax(weights)])

        cur_d = ((vals - centers[0]) ** 2).sum(1).astype(np.float64)
        for c in centers[1:]:
            cur_d = np.minimum(cur_d, ((vals - c) ** 2).sum(1))
        while len(centers) < ncol:
            score = cur_d * np.sqrt(weights)
            for c in centers:
                score[(vals == c).all(1)] = -1
            pick = vals[np.argmax(score)]
            centers.append(pick)
            cur_d = np.minimum(cur_d, ((vals - pick) ** 2).sum(1))

        pal = unique_rows(np.array(centers, np.int32))

    while len(pal) < ncol:
        d = ((vals[:, None, :] - pal[None, :, :]) ** 2).sum(2).min(1)
        cand = vals[np.argmax(d * weights)]
        if any(np.array_equal(cand, p) for p in pal):
            unused = [v for v in vals if not any(np.array_equal(v, p) for p in pal)]
            if not unused:
                cand = pal[-1]
            else:
                cand = unused[0]
        pal = np.vstack([pal, cand])

    pal = pal[:ncol].astype(np.int32)
    return pal[np.argsort(pal.mean(1))]


def init_groups_mean(tiles, npal):
    means = tiles.mean(1).astype(np.float64)
    cen = means[np.linspace(0, len(means) - 1, npal).astype(int)].copy()
    for _ in range(12):
        grp = ((means[:, None, :] - cen[None, :, :]) ** 2).sum(2).argmin(1)
        for g in range(npal):
            if (grp == g).any():
                cen[g] = means[grp == g].mean(0)
    return grp


def kmeans_features(feat, npal):
    cen = feat[np.linspace(0, len(feat) - 1, npal).astype(int)].astype(np.float64)
    grp = np.zeros(len(feat), np.int32)
    for _ in range(16):
        newgrp = ((feat[:, None, :] - cen[None, :, :]) ** 2).sum(2).argmin(1).astype(np.int32)
        if np.array_equal(newgrp, grp):
            break
        grp = newgrp
        for g in range(npal):
            if (grp == g).any():
                cen[g] = feat[grp == g].mean(0)
    return grp


def init_groups_hist(tiles, npal, total_colors):
    """全体 palette 候補への tile ヒストグラムで初期分割する。局所的な色の共起を拾う。"""
    gpal = weighted_palette(tiles.reshape(-1, 3), total_colors)
    d = ((tiles[:, :, None, :].astype(np.int32) - gpal[None, None, :, :]) ** 2).sum(3)
    lab = d.argmin(2)
    hist = np.zeros((tiles.shape[0], total_colors), np.float64)
    for t in range(tiles.shape[0]):
        hist[t] = np.bincount(lab[t], minlength=total_colors)
    hist /= np.maximum(hist.sum(1, keepdims=True), 1)
    return kmeans_features(hist, npal)


def spatial_groups(mode, npal):
    grp = np.zeros(TW * TH, np.int32)
    for ty in range(TH):
        for tx in range(TW):
            if mode == "x":
                g = min(npal - 1, tx * npal // TW)
            elif mode == "y":
                g = min(npal - 1, ty * npal // TH)
            else:
                g = (tx // 4 + ty // 4) % npal
            grp[ty * TW + tx] = g
    return grp


def palette_error(tiles, grp, pals):
    ntile = tiles.shape[0]
    total = 0.0
    for g, pal in enumerate(pals):
        m = (grp == g)
        if not m.any():
            continue
        d = ((tiles[m, :, None, :].astype(np.int32) - pal[None, None, :, :]) ** 2).sum(3)
        total += float(d.min(2).sum())
    return total


def diversify_palettes(tiles, grp, pals, ncols):
    """同一色の複数パレット重複を、各グループ内で不足している色へ置換して実効色数を増やす。"""
    pals = [p.copy() for p in pals]
    for _ in range(2):
        changed = False
        all_colors = [tuple(c) for pal in pals for c in pal]
        counts = {c: all_colors.count(c) for c in set(all_colors)}

        for g, pal in enumerate(pals):
            ncol = ncols[g]
            pix = tiles[grp == g].reshape(-1, 3)
            if len(pix) == 0:
                continue
            vals, weights = np.unique(snap_md_rgb(pix), axis=0, return_counts=True)
            vals = vals.astype(np.int32)
            weights = weights.astype(np.float64)
            if len(vals) <= len(unique_rows(pal)):
                continue

            d = ((vals[:, None, :] - pal[None, :, :]) ** 2).sum(2)
            lab = d.argmin(1)
            usage = np.zeros(ncol, np.float64)
            for i in range(ncol):
                usage[i] = weights[lab == i].sum()
            total_weight = max(float(weights.sum()), 1.0)
            base_err = float((d.min(1) * weights).sum())

            dup_idx = [i for i, c in enumerate(pal)
                       if counts.get(tuple(c), 0) > 1 and usage[i] / total_weight < 0.12]
            dup_idx.sort(key=lambda i: usage[i])
            for pi in dup_idx:
                current = {tuple(c) for p in pals for c in p}
                cur_err = d.min(1) * weights
                candidates = [v for v in vals if tuple(v) not in current]
                if not candidates:
                    break
                candidates = sorted(candidates,
                                    key=lambda v: cur_err[np.where((vals == v).all(1))[0][0]],
                                    reverse=True)[:10]

                best_pal = None
                best_err = None
                for cand in candidates:
                    trial = pal.copy()
                    trial[pi] = cand
                    td = ((vals[:, None, :] - trial[None, :, :]) ** 2).sum(2)
                    terr = float((td.min(1) * weights).sum())
                    if best_err is None or terr < best_err:
                        best_err = terr
                        best_pal = trial

                # 色数活用は副目的。局所誤差が大きく悪化する置換は画面に斑点を作るので捨てる。
                if best_pal is not None and best_err <= base_err * 1.025:
                    pal = best_pal
                    d = ((vals[:, None, :] - pal[None, :, :]) ** 2).sum(2)
                    lab = d.argmin(1)
                    usage = np.zeros(ncol, np.float64)
                    for i in range(ncol):
                        usage[i] = weights[lab == i].sum()
                    base_err = best_err
                    changed = True

            pals[g] = pal[np.argsort(pal.mean(1))]

        if not changed:
            break
    return pals


def optimize_palettes_from(tiles, grp, ncols):
    ntile = tiles.shape[0]
    npal = len(ncols)
    grp = grp.copy()
    pals = [weighted_palette(tiles[grp == g].reshape(-1, 3), ncols[g]) for g in range(npal)]
    prev_err = None

    for _ in range(ITERS):
        err = np.zeros((ntile, npal), np.float64)
        for g in range(npal):
            pal = pals[g]
            d = ((tiles[:, :, None, :].astype(np.int32) - pal[None, None, :, :]) ** 2).sum(3)
            err[:, g] = d.min(2).sum(1)

        newgrp = err.argmin(1).astype(np.int32)
        total_err = float(err[np.arange(ntile), newgrp].sum())
        if prev_err is not None and np.array_equal(newgrp, grp):
            break
        if prev_err is not None and total_err >= prev_err * 0.9995:
            grp = newgrp
            break
        grp = newgrp
        prev_err = total_err

        for g in range(npal):
            sel = tiles[grp == g]
            if len(sel):
                pals[g] = weighted_palette(sel.reshape(-1, 3), ncols[g], seed=pals[g])
            else:
                worst = int(np.argmax(err.min(1)))
                grp[worst] = g
                pals[g] = weighted_palette(tiles[worst].reshape(-1, 3), ncols[g], seed=pals[g])

    pals = diversify_palettes(tiles, grp, pals, ncols)
    return grp, pals, palette_error(tiles, grp, pals)


def tile_aware_palettes(tiles, ncols):
    """8x8 タイル単位の palette 制約込みで、palette 色と tile→palette 割当を最適化する。"""
    npal = len(ncols)
    total_cols = sum(ncols)
    inits = [
        init_groups_mean(tiles, npal),
        init_groups_hist(tiles, npal, total_cols),
        spatial_groups("x", npal),
        spatial_groups("y", npal),
        spatial_groups("checker", npal),
    ]

    best = None
    for grp0 in inits:
        grp, pals, err = optimize_palettes_from(tiles, grp0, ncols)
        unique = len({tuple(c) for pal in pals for c in pal})
        # 画質を主、同程度なら palette 活用度を副で選ぶ。
        score = err * (1.0 - min(unique, total_cols) * 0.00075)
        if best is None or score < best[0]:
            best = (score, grp, pals)
    return best[1], best[2]


def palette_caps(nsil):
    """各 VDP パレットで背景に使える色数。PAL0 は本文用 index0/13/14/15 を予約する。"""
    return [PAL0_BG_COLS - nsil, PAL_BG_COLS - nsil, PAL_BG_COLS - nsil, PAL_BG_COLS - nsil]


def palette_caps_no_pal0(nsil):
    return [PAL_BG_COLS - nsil, PAL_BG_COLS - nsil, PAL_BG_COLS - nsil]


def sil_base_for_palette(g, nsil):
    if nsil == 0:
        return 0
    return (13 - nsil) if g == 0 else (16 - nsil)


def build_palrows(pals, ncols, sil_colors, pal_offset):
    """各グループのパレットを 16 要素行へ。PAL0 は index0/13/14/15 を本文用に固定し、
    _S 背景では PAL0 index(13-nsil)..12 / PAL1..3 末尾へシルエット色を固定配置する。"""
    scs = [md_color(c) for c in (sil_colors or [])]
    rows = []
    nsil = len(scs)
    for g in range(NPAL):                         # 常に 4 パレット分出力
        row = [0] * 16
        if g == 0:
            row[0] = TEXT_SHADOW_VDP
            row[13] = CHOICE_VDP
            row[14] = TEXT_SHADOW_VDP
            row[15] = TEXT_WHITE_VDP
        pg = g - pal_offset
        if 0 <= pg < len(pals):
            for i in range(ncols[pg]):
                row[1 + i] = md_color(pals[pg][i])  # index1..ncol = 背景色
        if nsil and 0 <= pg < len(pals):
            base = sil_base_for_palette(g, nsil)
            for k, v in enumerate(scs):
                row[base + k] = v
        rows.append(row)
    return rows


def apply_sil_colors(palrows, sil_colors, use_pal0):
    """既存パレット行のシルエット予約 index だけを現在の色へ上書きする（背景量子化はそのまま）。
    シルエット色はタイル/マップ/背景色に影響しないので、色変更ではこれで足りる＝再量子化不要。"""
    scs = [md_color(c) for c in (sil_colors or [])]
    nsil = len(scs)
    if nsil == 0:
        return
    for g in range(NPAL):
        if g == 0 and not use_pal0:
            continue                                  # PAL0 を背景に使わない構成では PAL0 に予約色なし
        base = sil_base_for_palette(g, nsil)
        for k, v in enumerate(scs):
            palrows[g][base + k] = v


def bg_palette_unique(palrows, nsil, use_pal0):
    caps = palette_caps(nsil) if use_pal0 else palette_caps_no_pal0(nsil)
    pal_offset = 0 if use_pal0 else 1
    bgcols = []
    for pg, cap in enumerate(caps):
        row = palrows[pal_offset + pg]
        bgcols.extend(row[1:1 + cap])
    return len(set(bgcols)), len(bgcols)


def refine_palettes_v3(arr, grp, pals, exclude=None, extra=None):
    """genback の grp(タイル→パレット割当)を流用し、各パレット色を適応彩度 k-means で精緻化する。
    grp は長さ TH*TW の flat 配列（index = ty*TW + tx）。返り値は各 (ncol,3) の MD-snap RGB。
    exclude: 長さ TH*TW の bool。True のタイルは精緻化に使わない（flatramp の平坦タイルを除外し、
    detail 色が雪に引っ張られないようにする）。
    extra: {セル番号: [別状態の画素 (64,3), ...]}。タイルを差し替えるセルは同じパレットで
    どちらの絵も描くので、その状態の画素も色を選ぶ材料に入れる。"""
    arrF = ycc(arr)
    grp2 = grp.reshape(TH, TW)
    out = []
    for g in range(len(pals)):
        seed = np.asarray(pals[g], np.int32)
        cells = [(ty, tx) for ty, tx in np.argwhere(grp2 == g)
                 if exclude is None or not exclude[ty * TW + tx]]
        if len(cells) == 0 or len(seed) == 0:
            out.append(seed)
            continue
        pf = np.concatenate([arrF[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8].reshape(-1, 3)
                             for ty, tx in cells]
                            + [ycc(block.astype(np.float64))
                               for ty, tx in cells
                               for block in (extra or {}).get(int(ty) * TW + int(tx), [])])
        C = kmeans_adaptive(pf, ycc(seed.astype(np.float64)))
        out.append(ycc_to_rgb_snap(C).astype(np.int32))
    return out


# --- flatramp（案A 共有スノーランプ）---
# なめらかな面（雪・空）は、隣接タイルが別パレットに割り当てられると各パレットが微妙に違う色で
# 再現し「パッチワーク」になる。これを根治するため、平坦タイル（元画像の分散が小さい）の画素から
# K 色のランプを作り、全パレット末尾に同一色で予約する。平坦タイルはこのランプ色だけで描くので、
# どのパレットでも雪は完全に同一色＝パレット境界の段差が原理的にゼロ（ぼかしのような確率処理でない）。
# adjustments.txt で画像ごとに `flatramp=K` を指定したときだけ有効。
def tile_std(tiles):
    """各タイル（64画素）の RGB 標準偏差の大きさ。小さいほど『平坦』。"""
    tf = tiles.astype(np.float64)
    return np.sqrt(((tf - tf.mean(1, keepdims=True)) ** 2).sum(2).mean(1))


def build_flat_ramp(tiles, flat, K, lam, sat):
    """平坦タイル画素から K 色の共有ランプ（MD-snap RGB, 明るさ順, 重複除外）。
    彩度ペナルティ lam/sat を一時的に強めて低彩度の雪を中立色へ寄せる。"""
    flatpix = tiles[flat].reshape(-1, 3)
    if K <= 0 or len(flatpix) == 0:
        return np.zeros((0, 3), np.int32)
    seed = weighted_palette(flatpix, K).astype(np.float64)
    global LAM_CHROMA, SAT_THR
    _l, _s = LAM_CHROMA, SAT_THR
    LAM_CHROMA, SAT_THR = lam, sat
    C = kmeans_adaptive(ycc(flatpix.astype(np.float64)), ycc(seed))
    LAM_CHROMA, SAT_THR = _l, _s
    ramp = unique_rows(ycc_to_rgb_snap(C).astype(np.int32))
    return ramp[np.argsort(ramp.mean(1))]


# --- neutralize（近無彩色の脱色）---
# 量子化が「明るさを合わせるために 1 チャンネルだけ 1 ステップ上げた色」(例 (72,72,109)) を多用すると、
# 灰のはずの曇り空・雪面がシアン/青に転んで見える（しかもパレットごとに色味が違うのでブロックノイズ化）。
# neutralize は近無彩色（chroma<=NEUTRAL_CHROMA≒MD1ステップ）を輝度を保った真の灰へスナップして消す。
# adjustments.txt の `neutralize=cool|all` でだけ有効（off=既定）。
NEUTRAL_CHROMA = 37   # chroma がこの値以下（≒MD 1ステップ）なら無彩色（灰）とみなす対象


def neutralize_pal(pal, cool_only):
    """pal,(n,3) の MD-snap RGB の近無彩色を、輝度を保った真の灰へスナップして返す。
    cool_only=True は青み(B>R)の色だけ対象＝緑/黄/暖色は温存（曇り空のシアン斑点だけ消す用途）。
    False は近無彩色すべてを灰化。全パレットの灰域が同じ MD 8 段の真灰へ収束するので、
    シアンも、パレットごとの色味差（=ブロックノイズの本体）も同時に消える。"""
    pal = np.asarray(pal, np.int32)
    out = pal.copy()
    for i in range(len(pal)):
        r, g, b = int(pal[i, 0]), int(pal[i, 1]), int(pal[i, 2])
        chroma = max(r, g, b) - min(r, g, b)
        if not (0 < chroma <= NEUTRAL_CHROMA):
            continue
        if cool_only and not (b > r):
            continue
        L = 0.299 * r + 0.587 * g + 0.114 * b
        out[i] = snap_md_rgb(np.array([L, L, L], np.float64))
    return out


def process(path, darken, sky=0, sil_colors=None, use_pal0=True, resampling="dither",
            flatramp=0, flat_thr=7.0, ramp_lam=8.0, ramp_sat=40.0, neutralize="off", variants=None,
            levels=DEFAULT_LEVELS):
    """1 画像 → (タイルバイト列, map[768], pals[4][16])。
    sky は旧実装の空ランプ固定用パラメータで、現在は使わない。
    sil_colors: シルエット用 _S 素材では各パレットから予約色数ぶん背景色を減らす。
    resampling: 'dither'（既定, v3-fine 適応彩度パレット＋32x32順序ディザ＋疎所ランダム）/
                'nearest'（旧来の単純最近傍。パレット精緻化・ディザなし）。
    flatramp: >0 で案A 共有スノーランプを有効化（K=要求色数）。平坦タイル(分散<flat_thr)は
              全パレット共通の K 色ランプだけで描き、パレット境界のパッチワークを根治する。
              detail 色は実効ランプ色数ぶん減る。dither のときのみ有効。
    neutralize: 'off'（既定）/ 'cool'（青み B>R の近無彩色だけ灰化＝緑/黄/暖色は温存）/
                'all'（近無彩色すべて灰化）。曇り空・雪面のシアン斑点（=パレットごとに色味の違う
                ブロックノイズ）を消す。flatramp と併用可（共有ランプ色にも適用）。
    CPU 焼き込みで各セルの VRAM タイルを書き換えるため、通常背景も含めて全セルを固有タイルにする。
    variants: [(画像パス, [セル番号...]), ...] を渡すと、各画像の指定セルを本画像と同じ
              パレット・パレット割当・ディザで変換し、4 番目の戻り値 [{セル: タイル}, ...] として返す。
              タイルを差し替えるアニメーション（同じセルの別の絵）に使う。"""
    def load_rgb(source):
        img = Image.open(source).convert("RGB").resize((W, H), Image.LANCZOS)
        arr = (np.asarray(img, dtype=np.float32) * darken).clip(0, 255).astype(np.uint8)
        return dac_compensate(arr) if levels == "dac" else arr
    arr = load_rgb(path)
    tiles = arr.reshape(TH, 8, TW, 8, 3).transpose(0, 2, 1, 3, 4).reshape(TH * TW, 64, 3)
    ntile = tiles.shape[0]

    # 差し替えるセルは、同じパレット（タイルマップの属性は書き換えない）でどちらの絵も描く。
    # パレットを選ぶ段では、そのセルの画素を「本画像＋各 variant」の束にして、両方の色が
    # 選に入るようにする。本画像にない色が variant にしかないとき（重ね絵の人物など）に、
    # 本画像だけで選んだパレットで灰色になるのを防ぐ。
    variant_rgb = [(load_rgb(source), cells) for source, cells in (variants or [])]
    extra_pixels = {}
    for image, cells in variant_rgb:
        vtiles = image.reshape(TH, 8, TW, 8, 3).transpose(0, 2, 1, 3, 4).reshape(TH * TW, 64, 3)
        for cell in cells:
            extra_pixels.setdefault(int(cell), []).append(vtiles[int(cell)])
    if extra_pixels:
        states = max(len(blocks) for blocks in extra_pixels.values())
        stacked = np.tile(tiles, (1, 1 + states, 1))   # 状態のないセルは本画像の繰り返し
        for cell, blocks in extra_pixels.items():
            for i, block in enumerate(blocks):
                stacked[cell, 64 * (i + 1):64 * (i + 2)] = block
        tiles = stacked

    nsil = len(sil_colors or [])
    ncols = palette_caps(nsil) if use_pal0 else palette_caps_no_pal0(nsil)
    pal_offset = 0 if use_pal0 else 1

    # flatramp: 平坦タイルを検出し共有ランプを作る。detail パレットは色数を実効ランプ色数ぶん減らす。
    flat = ramp = None
    caps_detail = ncols
    if flatramp > 0 and resampling != "nearest":
        flat = tile_std(tiles) < flat_thr
        ramp = build_flat_ramp(tiles, flat, flatramp, ramp_lam, ramp_sat)
        if len(ramp) == 0:
            flat = ramp = None
        else:
            caps_detail = [max(1, c - len(ramp)) for c in ncols]

    grp, pals = tile_aware_palettes(tiles, caps_detail)

    order = []
    bmap = np.zeros(ntile, np.uint16)

    if resampling == "nearest":
        if neutralize != "off":
            pals = [neutralize_pal(p, neutralize == "cool") for p in pals]
        # 旧来: パレット精緻化もディザもせず、各画素を最近傍色へ割り当てる。
        def encode(source, t):
            g = int(grp[t])
            blk = source.reshape(TH, 8, TW, 8, 3).transpose(0, 2, 1, 3, 4).reshape(TH * TW, 64, 3)[t]
            idx = nearest(blk, pals[g])[0] + 1
            return bytes(((idx[r * 8 + 2 * j] << 4) | idx[r * 8 + 2 * j + 1])
                         for r in range(8) for j in range(4))
        prepare = lambda image: image
        for t in range(ntile):
            g = int(grp[t])
            li = len(order)
            order.append(encode(arr, t))
            bmap[t] = ((g + pal_offset) << 13) | li
    else:
        # v3-fine: 適応彩度パレットへ精緻化し、最近傍2色を順序ディザ＋疎所ランダムで内分する。
        pals = refine_palettes_v3(arr, grp, pals, exclude=flat, extra=extra_pixels)
        if ramp is not None:
            # 各パレット = detail(cap-K) ＋ 共有ランプ K（全パレット同一の末尾）。
            pals = [np.vstack([pals[g][:caps_detail[g]], ramp]) for g in range(len(pals))]
        if neutralize != "off":
            # 近無彩色を真灰へ。ディザ前なので neutralize 後の色で再ディザされる（忠実）。
            cool = (neutralize == "cool")
            pals = [neutralize_pal(p, cool) for p in pals]
            if ramp is not None:
                ramp = neutralize_pal(ramp, cool)
        # BAYER は全画面で連続させ、タイル境界をまたいでも階調が割れないようにする。
        mh, mw = BAYER32.shape
        bthr = np.tile(BAYER32, (H // mh + 1, W // mw + 1))[:H, :W]
        rfield = np.random.RandomState(DITHER_SEED).rand(H, W)
        def encode(arrf, t):
            ty, tx = divmod(t, TW)
            g = int(grp[t])
            if ramp is not None and flat[t]:
                pal = ramp.astype(np.float64)         # 平坦タイルは共有ランプ色のみ
                ibase = caps_detail[g]                # ランプは detail の後ろ
            else:
                pal = pals[g].astype(np.float64)
                ibase = 0
            blk = arrf[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8].reshape(64, 3)
            blkF, palF = ycc_pixels(blk), ycc_pixels(pal)        # 誤差は (Y, Cb, Cr) で測る
            d = ((blkF[:, None, :] - palF[None, :, :]) ** 2).sum(2)
            o2 = np.argsort(d, 1)[:, :2]          # 最近傍2色の index（0始まり）
            i0, i1 = o2[:, 0], o2[:, 1]
            c0, c1 = palF[i0], palF[i1]
            v = c1 - c0
            den = (v * v).sum(1) + 1e-6
            tproj = (((blkF - c0) * v).sum(1) / den).clip(0, 1)   # c0→c1 上の射影
            base = bthr[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8].reshape(64)
            rnd = rfield[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8].reshape(64)
            spar = np.minimum(tproj, 1 - tproj)   # 0=疎, 0.5=均衡
            a = np.clip(1 - spar / SPAR, 0, 1)    # 疎ほど乱数寄り（格子崩し）
            thr = (1 - a) * base + a * rnd
            sel = np.where(tproj > thr, i1, i0)   # 採用パレット index（0始まり）
            idx = (sel + ibase + 1).astype(np.int32)   # VDP パレット index（1..ncol）
            return bytes(((int(idx[r * 8 + 2 * j]) << 4) | int(idx[r * 8 + 2 * j + 1]))
                         for r in range(8) for j in range(4))
        prepare = lambda image: image.astype(np.float64)
        arrf = prepare(arr)
        for t in range(ntile):
            li = len(order)
            order.append(encode(arrf, t))
            bmap[t] = ((int(grp[t]) + pal_offset) << 13) | li

    palrows = build_palrows(pals, ncols, sil_colors, pal_offset)
    if variants is None:
        return b"".join(order), bmap, palrows
    variant_tiles = []
    for image, cells in variant_rgb:
        prepared = prepare(image)
        variant_tiles.append({int(t): encode(prepared, int(t)) for t in cells})
    return b"".join(order), bmap, palrows, variant_tiles


def img_name(im):
    return im.get("name") or im["path"].split("/")[-1].rsplit(".", 1)[0]


def resolve_path(path):
    """変換元を優先順位で解決する: blur_<basename>（x4＋ぼかし＋シャープ）→ hires_<basename> → 素の path。"""
    d, b = os.path.split(path)
    for prefix in ("blur_", "hires_"):
        cand = os.path.join(d, prefix + b)
        if os.path.exists(cand):
            return cand
    return path


def load_adjustments(scenario):
    """story/<scenario>/art/adjustments.txt を読み {name: {'gain':float, 'resampling':str}} を返す。
    行形式: '<name> key=value ...'（例: 'bg_ski_cloudy gain=1.3 resampling=nearest'）。
    既定は gain=1.0 / resampling=dither。空行と '#' 始まりのコメント行は無視。
    resampling: 'dither'（v3-fine 適応彩度＋順序ディザ, 既定）/ 'nearest'（旧来の単純最近傍）。
    deblock=R<thr>,K<n>[,L<lam>,S<sat>]: 案A 共有スノーランプ（パッチワーク根治）を有効化。
      R=平坦しきい値, K=ランプ要求色数, L=彩度ペナルティ(既定8), S=低彩度閾値(既定40)。
      例: 'bg_ski deblock=R7,K5'。指定のあった画像だけが対象（ブロックが気になる少数画像用）。
    neutralize=cool|all: 近無彩色（chroma≒MD1ステップ以下）を真灰へスナップ。cool=青み(B>R)のみ
      （緑/黄/暖色は温存）, all=近無彩色すべて。曇り空のシアン斑点を消す。例 'bg_ski_cloudy neutralize=cool'。
    dedup=1: 同一ピクセルのタイルを 1 枚へ重複除去し back_numtiles を実数へ縮める（VRAM/ROM 節約）。
      パレット bit は各セルで保持したままインデックスだけ再マップ。非 _S 背景専用（_S は焼き込みで
      共有タイルが壊れるので使わない）。例 'bg_pension resampling=nearest dedup=1'。
    pal0=on|off: PAL0 を使うか強制（既定=自動＝実効色数の多い方）。off にすると背景を PAL1..3 の
      3 パレットに収め、PAL0 全体を他用途（雪など）へ空ける。例 'bg_pension pal0=off dedup=1'。"""
    path = f"story/{scenario}/art/adjustments.txt"
    adj = {}
    if not os.path.exists(path):
        return adj

    def parse_deblock(val, ent):
        # 'R7,K5,L8,S40' 形式: 先頭文字=パラメータ, 残り=数値
        keymap = {"R": "flat_thr", "K": "flatramp", "L": "ramp_lam", "S": "ramp_sat"}
        for tok in val.split(","):
            tok = tok.strip()
            if len(tok) < 2 or tok[0] not in keymap:
                continue
            dst = keymap[tok[0]]
            try:
                ent[dst] = int(tok[1:]) if dst == "flatramp" else float(tok[1:])
            except ValueError:
                pass

    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        name = parts[0]
        ent = adj.setdefault(name, {})
        for tok in parts[1:]:
            if "=" not in tok:
                continue
            key, val = tok.split("=", 1)
            if key == "gain":
                try:
                    ent["gain"] = float(val)
                except ValueError:
                    pass
            elif key == "resampling":
                ent["resampling"] = val
            elif key == "deblock":
                parse_deblock(val, ent)
            elif key == "neutralize":
                if val in ("cool", "all", "off"):
                    ent["neutralize"] = val
            elif key == "dedup":
                ent["dedup"] = val not in ("0", "off", "false", "no")
            elif key == "pal0":
                if val in ("on", "off"):
                    ent["pal0"] = val          # PAL0 使用を強制（既定=自動選択）
    return adj


def dedup_tiles(tb, bmap):
    """同一ピクセルのタイルを 1 枚へ重複除去する。
    tb   : タイル画素の連結バイト列（n*32B, 8x8 4bpp）。
    bmap : 各セルの TILE_ATTR（(pal<<13)|index）。低 13bit がタイルインデックス。
    返り値: (縮めた tb, 再マップした bmap)。パレット/優先 bit(上位3)は各セルで保持。
    _S 背景（実行時にセル別タイルへ焼き込む）には使わないこと。"""
    n = len(tb) // 32
    tiles = [bytes(tb[i * 32:(i + 1) * 32]) for i in range(n)]
    to_new = {}
    order = []
    for t in tiles:
        if t not in to_new:
            to_new[t] = len(order)
            order.append(t)
    new_tb = b"".join(order)
    new_bmap = bmap.copy()
    for c in range(len(bmap)):
        v = int(bmap[c])
        new_bmap[c] = (v & 0xE000) | to_new[tiles[v & 0x1FFF]]   # 上位3bit(パレット/優先)保持
    return new_tb, new_bmap


def _bg_cache_key(src_path, eff_darken, sky, silcols, resampling, flatramp_key=None, neutralize="off",
                  pal0_force=None):
    """画像ごとのキャッシュキー（元画像の更新時刻＋量子化に効くパラメータ）。
    シルエット予約「色」は量子化に影響しないのでキーに入れない（色だけ差し替えで足りる＝再量子化不要）。
    ただし予約「色数」nsil は背景に使える色数を変えるのでキーに含める。
    flatramp_key / neutralize / pal0_force: 有効時のみ付加（無効時は従来キーと完全一致＝既存キャッシュを再利用）。"""
    try:
        mt = os.path.getmtime(src_path)
    except OSError:
        mt = 0.0
    key = (round(mt, 3), round(eff_darken, 6), sky, len(silcols or []), resampling, 2)
    if flatramp_key:
        key = key + flatramp_key
    if neutralize != "off":
        key = key + (neutralize,)
    if pal0_force:
        key = key + ("pal0=" + pal0_force,)
    return key


def main():
    scenario = sys.argv[1] if len(sys.argv) > 1 else "org"
    if scenario not in SCENARIOS:
        sys.exit(f"unknown scenario '{scenario}'. choices: {', '.join(SCENARIOS)}")
    force = "--force" in sys.argv                     # 既定はキャッシュで未変更をスキップ
    IMAGES = SCENARIOS[scenario]
    adj = load_adjustments(scenario)
    outdir = f"story/{scenario}/gen"
    os.makedirs(outdir, exist_ok=True)
    cachedir = f"{outdir}/.cache"                      # 画像ごとの量子化結果キャッシュ（.gitignore）
    os.makedirs(cachedir, exist_ok=True)
    blob = b""
    maps, pals, ntiles, offsets, names, nsils = [], [], [], [], [], []
    off = 0
    for im in IMAGES:
        silcols = im.get("sil")                       # シルエット予約色リスト or None
        nsil = len(silcols or [])
        ent = adj.get(img_name(im), {})               # adjustments.txt の調整
        gain = ent.get("gain", 1.0)                   # 輝度ゲイン
        resampling = ent.get("resampling", "dither")  # dither(既定) / nearest
        flatramp = ent.get("flatramp", 0)             # 案A 共有スノーランプ（0=無効, K=色数）
        flat_thr = ent.get("flat_thr", 7.0)
        ramp_lam = ent.get("ramp_lam", 8.0)
        ramp_sat = ent.get("ramp_sat", 40.0)
        neutralize = ent.get("neutralize", "off")     # 近無彩色の脱色（off/cool/all）
        pal0_force = ent.get("pal0")                  # None=自動 / "on" / "off"
        eff_darken = im["darken"] * gain
        src_path = resolve_path(im["path"])           # hires_ があれば優先
        # flatramp 有効時のみキーに付加（無効画像は従来キーのまま＝既存キャッシュを再利用）
        fr_key = (flatramp, flat_thr, ramp_lam, ramp_sat) if flatramp > 0 else None
        # 既定では生成済み（同一パラメータ）の画像をスキップ＝キャッシュから読む。--force で全再量子化。
        key = _bg_cache_key(src_path, eff_darken, im.get("sky", 0), silcols, resampling, fr_key,
                            neutralize=neutralize, pal0_force=pal0_force)
        cpath = f"{cachedir}/{img_name(im)}.pkl"
        data = None
        if not force and os.path.exists(cpath):
            try:
                c = pickle.load(open(cpath, "rb"))
                if c.get("key") == key:
                    data = c["data"]
            except Exception:
                data = None
        if data is not None:
            paluniq, use_pal0, paltotal, tb, bmap, palrows = data
            status = "cached"
        else:
            candidates = []
            pal0_opts = (False,) if pal0_force == "off" else (True,) if pal0_force == "on" else (False, True)
            for use_pal0 in pal0_opts:
                tb0, bmap0, palrows0 = process(src_path, eff_darken, im.get("sky", 0),
                                               sil_colors=silcols, use_pal0=use_pal0,
                                               resampling=resampling, flatramp=flatramp,
                                               flat_thr=flat_thr, ramp_lam=ramp_lam,
                                               ramp_sat=ramp_sat, neutralize=neutralize)
                uniq0, total0 = bg_palette_unique(palrows0, nsil, use_pal0)
                candidates.append((uniq0, use_pal0, total0, tb0, bmap0, palrows0))
            # 実効色数が多い方を採用。同数なら PAL0 非使用（textfb 共有パレットの影響範囲を狭める）。
            candidates.sort(key=lambda x: (x[0], not x[1]), reverse=True)
            paluniq, use_pal0, paltotal, tb, bmap, palrows = candidates[0]
            pickle.dump({"key": key, "data": (paluniq, use_pal0, paltotal, tb, bmap, palrows)},
                        open(cpath, "wb"))
            status = "regen"
        # シルエット予約色は再量子化せず、現在の色をパレットへ差し替えるだけ（色変更で再量子化しない）。
        apply_sil_colors(palrows, silcols, use_pal0)
        # dedup（キャッシュ後・組み立て時に適用＝再量子化不要）。非 _S 背景のみ許可。
        dedup_info = ""
        if ent.get("dedup"):
            if nsil:
                sys.exit(f"error: {img_name(im)} は _S 背景なので dedup できません（焼き込みで共有タイルが壊れる）")
            n0 = len(tb) // 32
            tb, bmap = dedup_tiles(tb, bmap)
            dedup_info = " [dedup %d->%d]" % (n0, len(tb) // 32)
        n = len(tb) // 32
        blob += tb
        maps.append(bmap); pals.append(palrows); ntiles.append(n); offsets.append(off)
        names.append(img_name(im)); nsils.append(nsil)
        off += n
        print(f"{img_name(im)}: tiles={n}, darken={im['darken']}"
              f"{' x gain%.2f' % gain if gain != 1.0 else ''}, "
              f"resampling={resampling}, "
              f"pal_unique={paluniq}/{paltotal}, pal0={'on' if use_pal0 else 'off'}"
              f"{' [sil x%d]' % nsil if nsil else ''}"
              f"{' [flatramp K=%d thr=%g]' % (flatramp, flat_thr) if flatramp else ''}"
              f"{' [neutralize:%s]' % neutralize if neutralize != 'off' else ''}{dedup_info} [{status}]")

    open(f"{outdir}/back_tiles.bin", "wb").write(blob)
    maxt = max(ntiles)
    N = len(IMAGES)
    TFB = 29 * 21   # src/textfb.h の TFB_MAIN_TILES（追加行は 0xD000 空き領域）
    EXTRA = 2 + 4   # debug palette bars + snow sprites
    print(f"images={N}, maxtiles={maxt}, total tiles={off}")
    print(f"VRAM: sys 16 + back(max) {maxt} + textfb {TFB} + debug/snow {EXTRA} "
          f"= {16 + maxt + TFB + EXTRA} / 1536")

    with open(f"{outdir}/back_img.h", "w") as f:
        f.write("#ifndef _BACK_IMG_H_\n#define _BACK_IMG_H_\n#include <genesis.h>\n\n")
        f.write(f"#define BACK_W {TW}\n#define BACK_H {TH}\n")
        f.write(f"#define BACK_IMAGES {N}\n#define BACK_MAXTILES {maxt}\n\n")
        f.write("extern const u16 back_map[BACK_IMAGES][BACK_W * BACK_H];\n")
        f.write("extern const u16 back_pal[BACK_IMAGES][4][16];\n")
        f.write("extern const u16 back_numtiles[BACK_IMAGES];\n")
        f.write("extern const u16 back_tileoffset[BACK_IMAGES];   // back_tiles 内のタイル開始位置\n")
        f.write("extern const char* const back_name[BACK_IMAGES]; // 背景名（デバッグ表示用, ASCII）\n")
        f.write("extern const u16 back_nsil[BACK_IMAGES];   // シルエット予約色数（0=通常背景, 2/3=_S）\n")
        f.write("#endif\n")

    with open(f"{outdir}/back_img.c", "w") as f:
        f.write('#include "back_img.h"\n\n')
        f.write("// scripts/genback.py 生成（複数画像 × 4 パレット背景, シーン切替用）\n")
        f.write("const u16 back_numtiles[BACK_IMAGES] = {" + ", ".join(str(n) for n in ntiles) + "};\n")
        f.write("const u16 back_tileoffset[BACK_IMAGES] = {" + ", ".join(str(o) for o in offsets) + "};\n")
        f.write("const char* const back_name[BACK_IMAGES] = {" + ", ".join('"%s"' % nm for nm in names) + "};\n")
        f.write("const u16 back_nsil[BACK_IMAGES] = {" + ", ".join(str(s) for s in nsils) + "};\n\n")
        f.write("const u16 back_pal[BACK_IMAGES][4][16] = {\n")
        for i in range(N):
            f.write("    {\n")
            for g in range(NPAL):
                f.write("        {" + ", ".join("0x%04X" % v for v in pals[i][g]) + "},\n")
            f.write("    },\n")
        f.write("};\n\n")
        f.write("const u16 back_map[BACK_IMAGES][BACK_W * BACK_H] = {\n")
        for i in range(N):
            f.write("    {\n")
            for y in range(TH):
                f.write("        " + ", ".join("0x%04X" % maps[i][y * TW + x] for x in range(TW)) + ",\n")
            f.write("    },\n")
        f.write("};\n")


if __name__ == "__main__":
    main()

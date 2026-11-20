# Picture-effect 83コマンド 実行観測仕様 v000

> 静的逆アセンブル `presentation_commands_v000.json` と、MesenCE上の実ROM実行
> `presentation_observations_v000.json` を統合した移植・命名仕様。

## 1. 結論

`$103A` のpicture-effect ID `$00–$52` は **83/83すべて実ハンドラ到達済み**。
ROMを書き換えず、手動操作もせず、実シナリオ背景・実scheduler・実PPU状態で各IDを
120 frameずつ観測した。全83件にhandler、実行時間、画面差分、WRAM/VRAM/CGRAM/OAM差分、
PPU shadow時系列があるため、移植ABIと再現試験の入力は揃っている。

重要な実測訂正は `$22`。旧静的名の `0→15` は逆で、実際は **INIDISP 15→0を
44 frameで行う高速暗転**。`$45` も15→0だが、各輝度を8 tick保持する低速暗転である。

## 2. 実行方法

1. Lua自動入力でタイトルからnew gameへ進み、実背景とscenario schedulerを初期化。
2. frame 9694の自然なpresentation `$45` 起動時、worker `$03:BB08` の
   `LDA $1C84`直前でmailbox IDだけを対象IDへ置換。
3. handler実行callbackで83/83の到達を確認し、各120 frameをPNGとCSVへ記録。
4. 前後のWRAM/VRAM/CGRAM/OAMを保存し、画面hash・平均輝度・PPU shadowを集約。

ROM byte、scheduler、stack、背景、palette、handler codeは変更していない。
生データは `out/presentation_lab/runs_v021/`（git管理外）にある。

## 3. 全83コマンド

`active`はmailbox bit15が立っていた観測frame数。別workerを起動してmailboxを先に
完了するコマンドもあるため、短い値は『画面効果なし』を意味しない。`frames`はeffect
active window内の異なる画面数。

| ID | 確定名 | handler | scenario使用 | active | frames | WRAM/VRAM/CGRAM/OAM差分byte | active中PPU変化 |
|---:|---|---|---:|---:|---:|---|---|
| `$00` | `finish_or_cancel_picture_effect_slots` | `$03:BC51` | 193 | 0 | 1 | 25074/0/0/0 | — |
| `$01` | `palette_luma_lookup_transform_and_commit` | `$03:C2E9` | 20 | 2 | 1 | 25680/0/312/0 | — |
| `$02` | `palette_max_component_transform_and_commit` | `$03:C35D` | 0 | 2 | 1 | 25684/0/368/0 | — |
| `$03` | `palette_complement_colorspace_transform_and_commit` | `$03:C3EE` | 0 | 3 | 1 | 25117/0/366/0 | — |
| `$04` | `picture_effect_04` | `$03:A372` | 0 | 2 | 1 | 27081/1791/18/0 | ts |
| `$05` | `vertical_squeeze_to_center` | `$03:A3EE` | 2 | 116 | 30 | 4764/3580/18/0 | tm, ts, cgadsub, renderer_state |
| `$06` | `vertical_scanline_stretch_distortion` | `$03:A5E2` | 2 | 121 | 30 | 2978/1791/18/0 | ts, cgadsub |
| `$07` | `bottom_up_scanline_shutter` | `$03:A6E4` | 4 | 121 | 34 | 2986/1791/18/0 | ts, cgadsub |
| `$08` | `run_overlay_animation_duration_0c` | `$03:DD3F` | 26 | 3 | 1 | 27193/1912/38/526 | ts |
| `$09` | `run_overlay_animation_duration_18` | `$03:DCE4` | 81 | 3 | 1 | 27042/1933/38/527 | ts |
| `$0A` | `run_shared_graphics_transfer_effect` | `$03:9826` | 0 | 3 | 1 | 24562/2961/8/0 | — |
| `$0B` | `run_overlay_transfer_variant_0` | `$03:9646` | 37 | 3 | 1 | 26416/3545/18/0 | — |
| `$0C` | `circular_iris_close` | `$03:B1C8` | 17 | 67 | 12 | 11027/0/0/0 | tm, ts, cgadsub |
| `$0D` | `picture_effect_0d` | `$03:B261` | 14 | 2 | 1 | 25099/0/0/0 | — |
| `$0E` | `picture_effect_0e` | `$03:948F` | 3 | 121 | 2 | 219/0/0/0 | — |
| `$0F` | `upload_graphics_4e0c_and_enable_bg1` | `$03:A135` | 10 | 4 | 1 | 25207/2178/16/0 | tm |
| `$10` | `upload_graphics_4e0c` | `$03:A24D` | 0 | 4 | 1 | 25201/1327/6/0 | ts |
| `$11` | `camera_flash_white` | `$03:B82E` | 9 | 2 | 1 | 25865/0/320/0 | — |
| `$12` | `gold_tint_silhouette_hold` | `$03:C6FF` | 9 | 88 | 2 | 10377/0/0/0 | tm, ts |
| `$13` | `picture_effect_13` | `$03:913D` | 0 | 2 | 1 | 27499/1791/18/0 | ts |
| `$14` | `picture_effect_14` | `$03:B4EE` | 38 | 2 | 1 | 25099/0/0/0 | — |
| `$15` | `whiteout_preserve_silhouette` | `$03:C108` | 4 | 121 | 12 | 1206/0/240/0 | — |
| `$16` | `rapid_whiteout_preserve_silhouette` | `$03:C14E` | 8 | 10 | 3 | 23195/0/0/0 | — |
| `$17` | `picture_effect_17` | `$03:B117` | 3 | 2 | 1 | 25101/0/0/0 | — |
| `$18` | `vertical_slit_close` | `$03:B168` | 3 | 18 | 5 | 20034/0/0/0 | tm, ts |
| `$19` | `picture_effect_19` | `$03:9F90` | 0 | 2 | 1 | 27410/2171/14/0 | — |
| `$1A` | `random_pixel_dissolve_to_black` | `$03:9F07` | 0 | 62 | 20 | 12711/2052/14/0 | tm, ts |
| `$1B` | `picture_effect_1b` | `$03:AF80` | 2 | 2 | 1 | 25098/0/0/0 | — |
| `$1C` | `horizontal_slit_close` | `$03:AF06` | 2 | 25 | 6 | 17614/0/0/0 | tm, cgadsub |
| `$1D` | `red_noise_silhouette_dissolve` | `$03:98DA` | 17 | 102 | 15 | 9145/9429/30/0 | inidisp, tm |
| `$1E` | `four_blade_diagonal_iris_close` | `$03:B44C` | 40 | 89 | 22 | 10841/0/0/0 | tm, ts, cgadsub |
| `$1F` | `start_luma_palette_transform` | `$03:C2D9` | 0 | 4 | 1 | 25269/0/312/0 | — |
| `$20` | `start_max_component_palette_transform` | `$03:C34D` | 0 | 4 | 1 | 25282/0/368/0 | — |
| `$21` | `picture_effect_21` | `$03:8AF5` | 10 | 2 | 1 | 25113/0/0/0 | cgadsub |
| `$22` | `master_brightness_fade_out_fast_44f` | `$03:9956` | 24 | 46 | 14 | 10791/0/0/0 | inidisp, tm, ts |
| `$23` | `whiteout_silhouette_immediate` | `$03:C210` | 0 | 11 | 2 | 23168/0/238/0 | — |
| `$24` | `disable_overlay_animation_mode` | `$03:DD97` | 22 | 2 | 1 | 25072/0/0/0 | — |
| `$25` | `enable_overlay_animation_mode_1` | `$03:DDA6` | 15 | 2 | 1 | 25077/0/0/0 | — |
| `$26` | `picture_effect_26` | `$03:E261` | 0 | 2 | 1 | 27868/1837/34/0 | ts |
| `$27` | `run_shared_graphics_transfer_effect` | `$03:9826` | 0 | 3 | 1 | 24562/2961/8/0 | — |
| `$28` | `cyan_palette_flash` | `$03:97C1` | 0 | 52 | 13 | 10790/0/0/0 | ts |
| `$29` | `picture_effect_29` | `$03:9112` | 0 | 2 | 1 | 27513/1791/18/0 | ts |
| `$2A` | `run_scanline_table_effect_variant_1` | `$03:913D` | 7 | 2 | 1 | 27499/1791/18/0 | ts |
| `$2B` | `picture_effect_2b` | `$03:916B` | 0 | 2 | 1 | 27062/1791/18/0 | ts |
| `$2C` | `blink_bg2_each_frame_until_cancelled` | `$03:9051` | 1 | 2 | 1 | 25094/0/0/0 | tm |
| `$2D` | `picture_effect_2d` | `$03:B112` | 1 | 2 | 1 | 25101/0/0/0 | — |
| `$2E` | `stepped_vertical_slit_close` | `$03:B163` | 4 | 45 | 12 | 10797/0/0/0 | tm, ts |
| `$2F` | `horizontal_line_collapse` | `$03:A46F` | 11 | 22 | 5 | 19289/0/0/0 | tm, cgadsub |
| `$30` | `picture_effect_30` | `$03:D2D3` | 10 | 121 | 2 | 220/0/0/0 | — |
| `$31` | `run_table_driven_white_palette_flashes` | `$03:8EFF` | 1 | 2 | 1 | 25605/0/192/0 | — |
| `$32` | `complete_immediately_no_effect` | `$03:BC4C` | 0 | 2 | 1 | 25071/0/0/0 | — |
| `$33` | `increment_effect_counter_24aa` | `$03:8BA3` | 6 | 2 | 1 | 25072/0/0/0 | — |
| `$34` | `picture_effect_34` | `$03:8A82` | 5 | 2 | 1 | 25114/0/0/0 | cgadsub |
| `$35` | `blink_bg2_21_frames` | `$03:8FF0` | 4 | 2 | 1 | 25094/0/0/0 | — |
| `$36` | `picture_effect_36` | `$03:B2ED` | 0 | 2 | 1 | 25427/0/0/0 | cgadsub |
| `$37` | `run_overlay_transfer_variant_1` | `$03:964B` | 16 | 3 | 1 | 26029/3158/18/0 | — |
| `$38` | `picture_effect_38` | `$03:DBB4` | 1 | 121 | 1 | 212/0/0/0 | — |
| `$39` | `increment_effect_counter_5d40` | `$03:DBAC` | 1 | 2 | 1 | 25072/0/0/0 | — |
| `$3A` | `red_diagonal_wipe_to_silhouette` | `$03:B6AC` | 10 | 72 | 10 | 11254/0/0/0 | tm, cgadsub |
| `$3B` | `picture_effect_3b` | `$03:D8C3` | 4 | 2 | 1 | 26086/1387/193/0 | renderer_state |
| `$3C` | `white_to_cyan_palette_flash` | `$03:C1AC` | 0 | 26 | 7 | 18612/0/240/0 | — |
| `$3D` | `white_flash_to_luma_palette` | `$03:C270` | 0 | 17 | 4 | 21180/0/312/0 | — |
| `$3E` | `complete_immediately_no_effect` | `$03:BC4C` | 0 | 2 | 1 | 25071/0/0/0 | — |
| `$3F` | `picture_effect_3f` | `$03:8A0A` | 6 | 2 | 1 | 25114/0/0/0 | mosaic, cgadsub |
| `$40` | `random_interval_white_palette_flashes_until_cancelled` | `$03:8F9B` | 2 | 2 | 1 | 25228/0/0/0 | — |
| `$41` | `profile_start_menu_three_options` | `$03:8035` | 2 | 121 | 5 | 2478/2240/2/0 | tm |
| `$42` | `resume_or_restart_menu` | `$03:815A` | 1 | 121 | 5 | 2173/873/0/0 | tm |
| `$43` | `chapter_or_restart_menu` | `$03:8172` | 2 | 121 | 5 | 2173/1013/0/0 | tm |
| `$44` | `delete_bookmark_confirmation_menu` | `$03:81AE` | 1 | 38 | 3 | 14918/0/0/0 | tm |
| `$45` | `master_brightness_fade_out_slow` | `$03:99AF` | 35 | 121 | 15 | 217/0/0/0 | inidisp |
| `$46` | `profile_start_menu_three_options_variant` | `$03:8056` | 2 | 121 | 5 | 2467/2013/2/0 | tm |
| `$47` | `set_motion_table_variant_2` | `$03:DE3F` | 2 | 2 | 1 | 25072/0/0/0 | — |
| `$48` | `set_motion_table_variant_3` | `$03:DE4A` | 6 | 2 | 1 | 25072/0/0/0 | — |
| `$49` | `set_motion_table_variant_1` | `$03:DE55` | 2 | 2 | 1 | 25072/0/0/0 | — |
| `$4A` | `set_motion_table_variant_0` | `$03:DE60` | 0 | 2 | 1 | 25071/0/0/0 | — |
| `$4B` | `sparkle_and_end_glyph_animation` | `$03:84FA` | 28 | 121 | 40 | 422/115/0/0 | — |
| `$4C` | `picture_effect_4c` | `$03:866E` | 3 | 4 | 1 | 26298/1791/18/0 | ts |
| `$4D` | `picture_effect_4d` | `$03:868C` | 0 | 12 | 1 | 21890/0/0/0 | mosaic |
| `$4E` | `picture_effect_4e` | `$03:8701` | 3 | 114 | 1 | 3176/1853/0/0 | cgadsub |
| `$4F` | `picture_effect_4f` | `$03:8BEB` | 2 | 2 | 1 | 25114/0/0/0 | cgadsub |
| `$50` | `progressively_mask_wram_buffer_2c00` | `$03:85FD` | 5 | 121 | 1 | 263/0/0/0 | — |
| `$51` | `progressively_mask_wram_buffer_3800` | `$03:8602` | 3 | 121 | 1 | 262/0/0/0 | — |
| `$52` | `profile_start_menu_two_options` | `$03:8071` | 1 | 121 | 5 | 2467/1997/2/0 | tm |

## 4. 画面から確定した主な演出族

- 幾何遷移: `$05`縦圧縮、`$07`走査線shutter、`$0C`円形iris、`$18/$2E`縦slit、
  `$1C`横slit、`$1E`4枚羽根iris、`$2F`水平線collapse。
- dissolve／wipe: `$1A`random pixel dissolve、`$1D`赤noise dissolve、
  `$3A`赤diagonal wipe。
- palette／輝度: `$12`gold silhouette、`$15/$16/$23`whiteout、`$22/$45`暗転、
  `$28`cyan flash、`$3C`white→cyan、`$3D`white→luma。
- UI: `$41/$46/$52` profile/start menu、`$42/$43` resume/chapter menu、
  `$44` bookmark削除確認。
- animation: `$4B` sparkle＋「終」glyph animation。

## 5. 解釈上の制約

単一の初期化済み背景を共通baselineにしたため、事前upload済み素材や外部cancelを要求する
loopは、画面不変でも内部処理がないとは限らない。`$38/$4E/$50/$51`などは静的CFG・
buffer差分・calleeを正本とし、今回の画面名を無理に付けていない。逆に幾何遷移、輝度、
menu文言のようにbaselineに依存せず識別できるものだけruntime名へ昇格した。

## 6. 再生成

```sh
.venv/bin/python tools/run_presentation_lab.py 0x00-0x52 \
  --output out/presentation_lab/runs_v021 --post-frames 120 --timeout 60 --jobs 4
.venv/bin/python tools/analyze_presentation_observations.py
.venv/bin/python tools/analyze_presentation_commands.py
.venv/bin/python tools/render_presentation_observation_report.py
```

;; The snow's sprites, moved in the frame interrupt (snow.c; converter/msx/msx_snow.py; docs/msx.md).
;;
;; void snow_vblank(void): while _snow_on, the scene's drift (its winds, 1/256 pixel a frame) moves two bases,
;; the near half's (the wind now) and the far half's (the wind before: snow.c steps the forest's), and each
;; sprite is drawn at its own place from its half's base (bit 7 of its pattern byte) plus the sway table's
;; offset at its phase (which steps a frame); the sprites' attributes (y, x, pattern) go to VRAM $7600.
;; Not while the main program writes VRAM (_vdp_busy: the address it set must stay; the sprites still
;; move), unless it streams with vdp_out (_vdp_resumable): then between its blocks, and its next address
;; (_vdp_out_at) is set again after. While _snow_hidden (the picture is black) the snow's first sprite's y is 216, which ends
;; the table.
;;
;; The staff roll (credits.c) shares the table: while _roll_on its sprites are the first _sprites_first of
;; _sprite_attributes (it writes them with interrupts off), and the snow takes the rest (32 less those; the
;; ones past them do not show). Without the snow the roll's table ends after its sprites.

        .module flakes
        .globl  _snow_vblank
        .globl  _snow_on
        .globl  _snow_hidden
        .globl  _snow_state
        .globl  _snow_sway
        .globl  _snow_wind
        .globl  _snow_base
        .globl  _vdp_busy
        .globl  _vdp_resumable
        .globl  _vdp_out_at
        .globl  _sprite_attributes
        .globl  _sprites_first
        .globl  _roll_on

VDP_DATA = 0x98
VDP_CTRL = 0x99
SPRITES = 32
SWAY = 64
STATE = 4                               ; per sprite: phase, x, y, pattern
END_Y = 216                             ; a sprite at this y ends the sprite table

        .area   _DATA
_snow_on:       .ds 1
_snow_hidden:   .ds 1
_snow_state:    .ds SPRITES * STATE
_snow_sway:     .ds SWAY * 2            ; signed x, y offsets in pixels
_snow_wind:     .ds 8                   ; x, y: 1/256 pixel a frame, the near half's then the far half's
_snow_base:     .ds 8                   ; x, y: 8.8 pixels, the near half's then the far half's
left:           .ds 1
_sprite_attributes: .ds SPRITES * 4
_sprites_first: .ds 1                   ; the roll's sprites, before the snow's
_roll_on:       .ds 1

        .area   RAMCODE                 ; in RAM (msx_rom.RAM_CODE): bank 0 has no room
_snow_vblank:
        ld      a, (_snow_on)
        or      a
        jp      z, roll_only
        ld      hl, (_snow_base)        ; the drift
        ld      de, (_snow_wind)
        add     hl, de
        ld      (_snow_base), hl
        ld      hl, (_snow_base + 2)
        ld      de, (_snow_wind + 2)
        add     hl, de
        ld      (_snow_base + 2), hl
        ld      hl, (_snow_base + 4)
        ld      de, (_snow_wind + 4)
        add     hl, de
        ld      (_snow_base + 4), hl
        ld      hl, (_snow_base + 6)
        ld      de, (_snow_wind + 6)
        add     hl, de
        ld      (_snow_base + 6), hl
        ld      a, (_sprites_first)
        add     a, a
        add     a, a
        ld      e, a
        ld      d, #0
        ld      hl, #_sprite_attributes
        add     hl, de
        ex      de, hl                  ; DE: the snow's first sprite
        ld      a, (_sprites_first)
        neg
        add     a, #SPRITES
        ld      (left), a
        ld      hl, #_snow_state
sprite:
        ld      a, (hl)                 ; phase + 1
        inc     a
        and     #SWAY - 1
        ld      (hl), a
        inc     hl
        add     a, a
        push    hl
        ld      hl, #_snow_sway
        add     a, l
        ld      l, a
        jr      nc, 1$
        inc     h
1$:     ld      c, (hl)                 ; C: sway x
        inc     hl
        ld      b, (hl)                 ; B: sway y
        pop     hl
        ld      a, (hl)                 ; x + sway x
        inc     hl
        add     a, c
        ld      c, a
        ld      a, (hl)                 ; y + sway y
        inc     hl
        add     a, b
        ld      b, a
        bit     7, (hl)                 ; its half: the far's base
        jr      nz, 3$
        ld      a, (_snow_base + 3)     ; + the near's base y, x
        add     a, b
        ld      b, a
        ld      a, (_snow_base + 1)
        jr      4$
3$:     ld      a, (_snow_base + 7)
        add     a, b
        ld      b, a
        ld      a, (_snow_base + 5)
4$:     add     a, c
        ld      c, a
        ld      a, b
        cp      #END_Y
        jr      nz, 2$
        inc     a                       ; never the table's end
2$:     ld      (de), a
        inc     de
        ld      a, c
        ld      (de), a
        inc     de
        ld      a, (hl)                 ; the pattern
        and     #0x7F
        inc     hl
        ld      (de), a
        inc     de
        inc     de
        ld      a, (left)
        dec     a
        ld      (left), a
        jr      nz, sprite

        ld      a, (_snow_hidden)
        or      a
        jr      z, upload
        jr      end_table
roll_only:
        ld      a, (_roll_on)
        or      a
        ret     z
end_table:                              ; the table ends at the snow's first sprite
        ld      a, (_sprites_first)
        add     a, a
        add     a, a
        ld      e, a
        ld      d, #0
        ld      hl, #_sprite_attributes
        add     hl, de
        ld      (hl), #END_Y
upload:
        ld      a, (_vdp_busy)
        or      a
        jr      z, 7$
        ld      a, (_vdp_resumable)
        or      a
        ret     z
7$:     ld      a, #1                   ; VRAM $7600: A16-A14 = 001
        out     (VDP_CTRL), a
        ld      a, #0x8E
        out     (VDP_CTRL), a
        xor     a
        out     (VDP_CTRL), a
        ld      a, #0x40 | 0x36
        out     (VDP_CTRL), a
        ld      hl, #_sprite_attributes
        ld      bc, #(SPRITES * 4) * 256 + VDP_DATA
        otir
        ld      a, (_vdp_busy)
        or      a
        ret     z
        ld      hl, (_vdp_out_at + 1)   ; the stream's next address again: H bit 0 = A16, L = A15-A8
        ld      a, l
        rlca
        rlca
        and     #3
        ld      b, a
        ld      a, h
        add     a, a
        add     a, a
        or      b
        and     #7
        out     (VDP_CTRL), a           ; R#14: A16-A14
        ld      a, #0x8E
        out     (VDP_CTRL), a
        ld      a, (_vdp_out_at)
        out     (VDP_CTRL), a           ; A7-A0
        ld      a, l
        and     #0x3F
        or      #0x40
        out     (VDP_CTRL), a           ; A13-A8, write
        ret

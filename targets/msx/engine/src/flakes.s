;; The snow's sprites, moved in the frame interrupt (snow.c; converter/msx/msx_snow.py; docs/msx.md).
;;
;; void snow_vblank(void): while _snow_on, the scene's drift (its wind, 1/256 pixel a frame) moves a base
;; shared by all sprites, and each sprite is drawn at its own place from the base plus the sway table's
;; offset at its phase (which steps a frame); the 32 sprites' attributes (y, x, pattern) go to VRAM $7600.
;; Not while the main program streams to VRAM (_vdp_busy: the address it set must stay); the sprites
;; still move. While _snow_hidden (the picture is black) the first sprite's y is 216, which ends the table.

        .module flakes
        .globl  _snow_vblank
        .globl  _snow_on
        .globl  _snow_hidden
        .globl  _snow_state
        .globl  _snow_sway
        .globl  _snow_wind
        .globl  _snow_base
        .globl  _vdp_busy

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
_snow_wind:     .ds 4                   ; x, y: 1/256 pixel a frame
_snow_base:     .ds 4                   ; x, y: 8.8 pixels
left:           .ds 1
attributes:     .ds SPRITES * 4

        .area   _CODE
_snow_vblank:
        ld      a, (_snow_on)
        or      a
        ret     z
        ld      hl, (_snow_base)        ; the drift
        ld      de, (_snow_wind)
        add     hl, de
        ld      (_snow_base), hl
        ld      hl, (_snow_base + 2)
        ld      de, (_snow_wind + 2)
        add     hl, de
        ld      (_snow_base + 2), hl
        ld      a, #SPRITES
        ld      (left), a
        ld      hl, #_snow_state
        ld      de, #attributes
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
        ld      a, (hl)                 ; y + sway y + base y
        inc     hl
        add     a, b
        ld      b, a
        ld      a, (_snow_base + 3)
        add     a, b
        cp      #END_Y
        jr      nz, 2$
        inc     a                       ; never the table's end
2$:     ld      (de), a
        inc     de
        ld      a, (_snow_base + 1)     ; x + base x
        add     a, c
        ld      (de), a
        inc     de
        ld      a, (hl)                 ; the pattern
        inc     hl
        ld      (de), a
        inc     de
        inc     de
        ld      a, (left)
        dec     a
        ld      (left), a
        jr      nz, sprite

        ld      a, (_vdp_busy)
        or      a
        ret     nz
        ld      a, (_snow_hidden)
        or      a
        jr      z, 3$
        ld      a, #END_Y
        ld      (attributes), a
3$:     ld      a, #1                   ; VRAM $7600: A16-A14 = 001
        out     (VDP_CTRL), a
        ld      a, #0x8E
        out     (VDP_CTRL), a
        xor     a
        out     (VDP_CTRL), a
        ld      a, #0x40 | 0x36
        out     (VDP_CTRL), a
        ld      hl, #attributes
        ld      bc, #(SPRITES * 4) * 256 + VDP_DATA
        otir
        ret

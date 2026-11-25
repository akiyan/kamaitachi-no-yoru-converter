;; MSX runtime: the sway of the picture ($103A $2A; converter/msx/msx_wave.py, docs/msx.md).
;;
;; The display adjust (R#18) moves the whole screen sideways. While the sway is on (scene.c: R#0's IE1 set and
;; H.KEYI on wave_line), the frame interrupt (wave_vblank) sets the first band's shift and asks for a line
;; interrupt at the band's last line; each line interrupt sets the next band's shift and the next line. The
;; shifts come from _wave_page, the frame's amplitude's 128 values (scene.c copies it from the ROM), at the
;; frame count plus 3 x the band's middle source line.
;; In RAM: H.KEYI comes before the BIOS knows which interrupt it is, with page 1 on either code bank.

        .module wave
        .globl  _wave_page
        .globl  _wave_count
        .globl  _wave_vblank
        .globl  _wave_line

VDP_CTRL = 0x99
BAND = 8
LINES = 212
FIRST = 30                              ; 3 x (CROP_TOP + BAND / 2): msx_wave.defines' WAVE_FIRST
STEP = 24                               ; 3 x BAND

        .area   _DATA
_wave_page:     .ds 128
_wave_count:    .ds 2                   ; frames since the sway began
phase:          .ds 1                   ; the band's place in the page
line:           .ds 1                   ; the line of the next interrupt

        .area   RAMCODE

;; void wave_vblank(void): from the frame interrupt, while the sway is on.
_wave_vblank:
        ld      hl, (_wave_count)
        inc     hl
        ld      (_wave_count), hl
        ld      a, l
        add     a, #FIRST
        and     #0x7F
        ld      (phase), a
        ld      a, #BAND - 1
        ld      (line), a
        out     (VDP_CTRL), a
        ld      a, #0x80 | 19
        out     (VDP_CTRL), a           ; R#19: the first band's last line
        jr      shift

;; H.KEYI: every interrupt. A line interrupt (S#1 bit 0, cleared by reading it) moves to the next band.
_wave_line:
        ld      a, #1
        out     (VDP_CTRL), a
        ld      a, #0x80 | 15
        out     (VDP_CTRL), a           ; S#1
        in      a, (VDP_CTRL)
        ld      b, a
        xor     a
        out     (VDP_CTRL), a
        ld      a, #0x80 | 15
        out     (VDP_CTRL), a           ; S#0 again, for the BIOS
        rr      b
        ret     nc
        ld      a, (phase)
        add     a, #STEP
        and     #0x7F
        ld      (phase), a
        ld      a, (line)
        add     a, #BAND
        ld      (line), a
        cp      #LINES
        jr      nc, shift               ; the last band: no line after it
        out     (VDP_CTRL), a
        ld      a, #0x80 | 19
        out     (VDP_CTRL), a
shift:
        ld      a, (phase)
        ld      l, a
        ld      h, #0
        ld      de, #_wave_page
        add     hl, de
        ld      a, (hl)
        out     (VDP_CTRL), a
        ld      a, #0x80 | 18
        out     (VDP_CTRL), a           ; R#18: the display adjust
        ret

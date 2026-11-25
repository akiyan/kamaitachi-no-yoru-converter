;; Fast VRAM output (vdp.c's vdp_fast_write and the frame stream of front.c; docs/msx.md):
;; _vdp_out writes _vdp_out_count bytes from _vdp_out_src to the VRAM address already set, 256 at
;; a time with OTIR (21 cycles a byte; the V9938 takes bytes that fast in its bitmap modes). Each block
;; goes with interrupts off and _vdp_out_at follows the address; between blocks the frame interrupt may
;; use the VDP (the sprites, flakes.s) and set that address again (2026-11-25: the sprites stood still
;; for the 16-20 frames of a picture's load).
;; _front_rows writes _fr_rows rows of _fr_n bytes from _fr_src (left there after them) to SCREEN5
;; rows from _fr_y (256 x page + row) at byte _fr_x: VRAM address y x 128 + x, set a row at a time
;; with interrupts off.

        .module out
        .globl  _vdp_out
        .globl  _vdp_out_src
        .globl  _vdp_out_count
        .globl  _vdp_out_at
        .globl  _front_rows
        .globl  _fr_y
        .globl  _fr_x
        .globl  _fr_n
        .globl  _fr_rows
        .globl  _fr_src

VDP_DATA = 0x98
VDP_CTRL = 0x99

        .area   _DATA
_vdp_out_src:   .ds 2
_vdp_out_count: .ds 2
_vdp_out_at:    .ds 4                   ; the next byte's VRAM address (vdp_fast_write sets it)
_fr_y:          .ds 2
_fr_x:          .ds 1
_fr_n:          .ds 1
_fr_rows:       .ds 1
_fr_src:        .ds 2

        .area   RAMCODE                 ; linked to RAM (msx_rom.RAM_CODE): it runs before the story only
_vdp_out::
        ld      hl, (_vdp_out_src)
        ld      de, (_vdp_out_count)
        ld      c, #VDP_DATA
blocks:
        ld      a, d
        or      a
        jr      z, rest
        ld      b, #0                   ; 256 bytes
        di
        otir
        push    hl
        ld      hl, (_vdp_out_at + 1)
        inc     hl
        ld      (_vdp_out_at + 1), hl
        pop     hl
        ei                              ; a frame interrupt waiting comes after the next instruction
        dec     d
        jr      blocks
rest:
        ld      a, e
        or      a
        ret     z
        ld      b, e
        di
        otir
        ei
        ret

_front_rows::
        ld      hl, (_fr_src)
        ld      de, (_fr_y)
row:
        ld      a, e                    ; R#14 = A16-A14 = (y >> 7) & 7
        rlca
        and     #1
        ld      c, a
        ld      a, d
        add     a, a
        or      c
        and     #7
        di
        out     (VDP_CTRL), a
        ld      a, #0x8E
        out     (VDP_CTRL), a
        ld      a, e                    ; A7-A0 = (y & 1) << 7 | x
        rrca
        and     #0x80
        ld      c, a
        ld      a, (_fr_x)
        or      c
        out     (VDP_CTRL), a
        ld      a, e                    ; 0x40 | A13-A8 = (y >> 1) & 0x3F
        srl     a
        and     #0x3F
        or      #0x40
        out     (VDP_CTRL), a
        ei
        ld      a, (_fr_n)
        ld      b, a
        ld      c, #VDP_DATA
        otir
        inc     de
        ld      a, (_fr_rows)
        dec     a
        ld      (_fr_rows), a
        jr      nz, row
        ld      (_fr_src), hl
        ret

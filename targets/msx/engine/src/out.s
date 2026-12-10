;; Fast VRAM output (vdp.c's vdp_fast_write and the frame stream of front.c; docs/msx.md):
;; _vdp_out writes _vdp_out_count bytes from _vdp_out_src to the VRAM address already set, 256 at
;; a time with OTIR (21 cycles a byte; the V9938 takes bytes that fast in its bitmap modes). Each block
;; goes with interrupts off and _vdp_out_at follows the address; between blocks the frame interrupt may
;; use the VDP (the sprites, flakes.s) and set that address again (2026-11-25: the sprites stood still
;; for the 16-20 frames of a picture's load).
;; _vdp_unpack writes the codes at _vdp_out_src (in bank _unpack_bank, in the data window) to the VRAM address
;; already set, until their END (msx_runs and msx_scene.stream: $00-$7F n: n + 1 bytes as they are; $80-$FD n: the
;; next byte n - $80 + 3 times; $FE: on at the next bank's start; $FF: the end). Each code goes with interrupts
;; off and _vdp_out_at advanced past it, as vdp_out's blocks; the data window is left on the last bank.
;; _front_rows writes _fr_rows rows of _fr_n bytes from _fr_src (left there after them) to SCREEN5
;; rows from _fr_y (256 x page + row) at byte _fr_x: VRAM address y x 128 + x, set a row at a time
;; with interrupts off.
;; _front_copies gives the VDP the stream's copies (op 3: sx/2, sy, dx/2, dy, bytes, rows) from _fr_src
;; (after the first one's op byte) and the copies right after it, each once the one before ended (S#2's
;; CE, read with interrupts off as vdp.c's); _fr_src is left at the next op. (2026-11-25: front.c set each
;; up in C, about 1500 cycles a copy; the logo's slide gives 90 copies a frame.)

        .module out
        .globl  _vdp_out
        .globl  _vdp_out_src
        .globl  _vdp_out_count
        .globl  _vdp_out_at
        .globl  _vdp_unpack
        .globl  _unpack_bank
        .globl  _data_bank
        .globl  _front_rows
        .globl  _front_copies
        .globl  _fr_y
        .globl  _fr_x
        .globl  _fr_n
        .globl  _fr_rows
        .globl  _fr_src

VDP_DATA = 0x98
VDP_CTRL = 0x99
VDP_INDIRECT = 0x9B
COPY = 3

        .area   _DATA
_vdp_out_src:   .ds 2
_vdp_out_count: .ds 2
_vdp_out_at:    .ds 4                   ; the next byte's VRAM address (vdp_fast_write sets it)
_unpack_bank:   .ds 2                   ; the bank of vdp_unpack's codes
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

_vdp_unpack::
        ld      hl, (_unpack_bank)
        call    _data_bank
        ld      hl, (_vdp_out_src)
        ld      c, #VDP_DATA
unpack_code:
        ld      a, (hl)
        inc     hl
        cp      #0x80
        jr      c, unpack_literal
        cp      #0xFE
        jr      c, unpack_fill
        ret     nz                      ; $FF: the end
        ld      hl, (_unpack_bank)      ; $FE: the next bank
        inc     hl
        ld      (_unpack_bank), hl
        call    _data_bank
        ld      hl, #0x8000
        jr      unpack_code
unpack_literal:
        inc     a
        ld      b, a
        ld      e, a
        di
        otir
        call    unpack_at
        ei
        jr      unpack_code
unpack_fill:
        sub     #0x80 - 3
        ld      b, a
        ld      e, a
        ld      a, (hl)
        inc     hl
        di
1$:     out     (c), a
        djnz    1$
        call    unpack_at
        ei
        jr      unpack_code
unpack_at:                              ; _vdp_out_at += E
        push    hl
        ld      hl, #_vdp_out_at
        ld      a, (hl)
        add     a, e
        ld      (hl), a
        jr      nc, 2$
        inc     hl
        inc     (hl)
        jr      nz, 2$
        inc     hl
        inc     (hl)
2$:     pop     hl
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

_front_copies::
        ld      hl, (_fr_src)
copy_wait:
        di
        ld      a, #2
        out     (VDP_CTRL), a
        ld      a, #0x8F
        out     (VDP_CTRL), a
        in      a, (VDP_CTRL)
        rra                             ; CE
        ld      a, #0
        out     (VDP_CTRL), a
        ld      a, #0x8F
        out     (VDP_CTRL), a
        jr      nc, copy_go
        ei
        jr      copy_wait
copy_go:
        ld      a, #32                  ; R#17: from R#32, auto-increment
        out     (VDP_CTRL), a
        ld      a, #0x91
        out     (VDP_CTRL), a
        ld      c, #VDP_INDIRECT
        ld      a, (hl)                 ; SX
        add     a, a
        out     (c), a
        xor     a
        out     (c), a
        inc     hl
        outi                            ; SY
        outi
        ld      a, (hl)                 ; DX
        add     a, a
        out     (c), a
        xor     a
        out     (c), a
        inc     hl
        outi                            ; DY
        outi
        ld      a, (hl)                 ; NX: 256 at most
        add     a, a
        out     (c), a
        ld      a, #0
        adc     a, a
        out     (c), a
        inc     hl
        outi                            ; NY
        xor     a
        out     (c), a
        out     (c), a                  ; CLR
        out     (c), a                  ; ARG
        ld      a, #0xD0                ; HMMM
        out     (c), a
        ei
        ld      a, (hl)
        cp      #COPY
        jr      nz, copy_done
        inc     hl
        jr      copy_wait
copy_done:
        ld      (_fr_src), hl
        ret

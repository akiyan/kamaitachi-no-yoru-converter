;; Glyph drawing into a SCREEN5 VRAM page (text.c's draw_glyph draws into page 2; docs/msx.md).
;;
;; void glyph_blit(void): draws one glyph from its masks (converter/msx/msx_text.glyph_masks,
;; for the glyph's x parity), read through the page 2 window from _blit_src: a 2-byte bitmap of
;; the 15 rows drawn, then per row 9 x (keep, ink, shadow). For each drawn row it reads
;; _blit_n bytes of VRAM at _blit_addr (+128 a row, in the page _blit_page selects), sets
;;   byte = (byte & keep) | (ink & colour x 0x11) | shadow
;; and writes them back. Interrupts are off while a row's VRAM address is set and its bytes
;; move (the BIOS frame interrupt reads S#0). The converter works the masks out, so the Z80
;; of an MSX2 draws a glyph well within a frame.

        .module blit
        .globl  _glyph_blit
        .globl  _blit_addr
        .globl  _blit_n
        .globl  _blit_ink
        .globl  _blit_page
        .globl  _blit_src

VDP_DATA = 0x98
VDP_CTRL = 0x99
ROWS = 15
ROW_BYTES = 27

        .area   _DATA
_blit_addr:     .ds 2
_blit_n:        .ds 1
_blit_ink:      .ds 1
_blit_page:     .ds 1                   ; R#14 bits A16-A15 of the page (page 2: 4)
_blit_src:      .ds 2
rows_bits:      .ds 2
row_src:        .ds 2
rows_left:      .ds 1
colour:         .ds 1
buf:            .ds 10

        .area   _CODE
_glyph_blit:
        ld      a, (_blit_ink)
        and     #0x0F
        ld      b, a
        rlca
        rlca
        rlca
        rlca
        or      b
        ld      (colour), a             ; colour x 0x11
        ld      hl, (_blit_src)
        ld      e, (hl)
        inc     hl
        ld      d, (hl)
        inc     hl
        ld      (rows_bits), de
        ld      (row_src), hl
        ld      a, #ROWS
        ld      (rows_left), a
row:
        ld      hl, (rows_bits)
        srl     h
        rr      l
        ld      (rows_bits), hl
        jr      nc, next_row            ; nothing in this row

        di
        call    read_address
        ld      a, (_blit_n)
        ld      b, a
        ld      hl, #buf
        ld      c, #VDP_DATA
        inir
        ei

        ld      a, (colour)
        ld      c, a                    ; C: colour x 0x11
        ld      de, (row_src)           ; DE: the row's masks
        ld      hl, #buf
        ld      a, (_blit_n)
        ld      b, a
byte:
        ld      a, (de)                 ; keep
        and     (hl)
        ld      (hl), a
        inc     de
        ld      a, (de)                 ; ink
        and     c
        or      (hl)
        ld      (hl), a
        inc     de
        ld      a, (de)                 ; shadow
        or      (hl)
        ld      (hl), a
        inc     de
        inc     hl
        djnz    byte

        di
        call    write_address
        ld      a, (_blit_n)
        ld      b, a
        ld      hl, #buf
        ld      c, #VDP_DATA
        otir
        ei

next_row:
        ld      hl, (row_src)
        ld      de, #ROW_BYTES
        add     hl, de
        ld      (row_src), hl
        ld      hl, (_blit_addr)
        ld      de, #128
        add     hl, de
        ld      (_blit_addr), hl
        ld      a, (rows_left)
        dec     a
        ld      (rows_left), a
        jr      nz, row
        ret

;; Set the VRAM address _blit_addr (within the page _blit_page selects) to read or write.
;; Called with interrupts off.
read_address:
        ld      hl, (_blit_addr)
        ld      a, h
        and     #0x3F
        jr      set_address
write_address:
        ld      hl, (_blit_addr)
        ld      a, h
        and     #0x3F
        or      #0x40
set_address:
        push    af
        ld      a, h
        rlca
        rlca
        and     #0x01                   ; A14; A16 and A15 from _blit_page
        push    hl
        ld      hl, #_blit_page
        or      (hl)
        pop     hl
        out     (VDP_CTRL), a
        ld      a, #0x8E                ; R#14
        out     (VDP_CTRL), a
        ld      a, l
        out     (VDP_CTRL), a
        pop     af
        out     (VDP_CTRL), a
        ret

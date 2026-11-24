;; Glyph drawing into a SCREEN5 VRAM page (text.c's draw_loaded draws into page 2; docs/msx.md).
;;
;; void glyph_blit(void): for each of _blit_rows rows, reads _blit_n bytes of VRAM from
;; _blit_addr (+128 per row), puts the ink colour where the row's ink mask has a bit and
;; colour 14 (the shadow) where its shade mask has one, and writes the bytes back. Other
;; pixels keep their colour. _blit_masks holds per row: ink high, ink low, shade high,
;; shade low (bit 15 is the leftmost pixel); a row without bits is skipped. _blit_odd is 1
;; when the first pixel is the low nibble of the first byte. Interrupts are off while a
;; row's VRAM address is set and its bytes move (the BIOS frame interrupt reads S#0).

        .module blit
        .globl  _glyph_blit
        .globl  _blit_addr
        .globl  _blit_rows
        .globl  _blit_n
        .globl  _blit_odd
        .globl  _blit_ink
        .globl  _blit_masks
        .globl  _blit_page

VDP_DATA = 0x98
VDP_CTRL = 0x99
SHADOW_HIGH = 0xE0
SHADOW_LOW = 0x0E

        .area   _DATA
_blit_addr:     .ds 2
_blit_rows:     .ds 1
_blit_n:        .ds 1
_blit_odd:      .ds 1
_blit_ink:      .ds 1
_blit_masks:    .ds 4 * 16
_blit_page:     .ds 1                   ; R#14 bits A16-A15 of the page (page 2: 4)
ink_high:       .ds 1
rows_left:      .ds 1
pairs_left:     .ds 1
buf:            .ds 10

        .area   _CODE
_glyph_blit:
        push    ix
        ld      a, (_blit_ink)
        rlca
        rlca
        rlca
        rlca
        ld      (ink_high), a
        ld      a, (_blit_rows)
        ld      (rows_left), a
        ld      ix, #_blit_masks
row:
        ld      a, 0 (ix)
        or      a, 1 (ix)
        or      a, 2 (ix)
        or      a, 3 (ix)
        jp      z, next_row

        ;; read the row's bytes
        di
        call    read_address
        ld      a, (_blit_n)
        ld      b, a
        ld      hl, #buf
        ld      c, #VDP_DATA
        inir
        ei

        ld      d, 0 (ix)               ; ink mask
        ld      e, 1 (ix)
        ld      b, 2 (ix)               ; shade mask
        ld      c, 3 (ix)
        ld      hl, #buf
        ld      a, (_blit_odd)
        or      a
        ld      a, #8
        jr      z, 1$
        call    low_pixel               ; odd: the first pixel in the first byte's low nibble,
        inc     hl                      ; then 7 pairs and a last high nibble
        ld      a, #7
1$:     ld      (pairs_left), a
pair:
        call    high_pixel
        call    low_pixel
        inc     hl
        ld      a, (pairs_left)
        dec     a
        ld      (pairs_left), a
        jr      nz, pair
        ld      a, (_blit_odd)
        or      a
        call    nz, high_pixel

        ;; write the row back
        di
        call    write_address
        ld      a, (_blit_n)
        ld      b, a
        ld      hl, #buf
        ld      c, #VDP_DATA
        otir
        ei

next_row:
        ld      hl, (_blit_addr)
        ld      de, #128
        add     hl, de
        ld      (_blit_addr), hl
        ld      de, #4
        add     ix, de
        ld      a, (rows_left)
        dec     a
        ld      (rows_left), a
        jp      nz, row
        pop     ix
        ret

;; Set the VRAM address _blit_addr (within the page _blit_page selects) to read or write.
;; Called with interrupts off; keeps BC, DE, IX.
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

;; The next pixel (top bits of DE ink, BC shade) into (HL)'s high nibble.
high_pixel:
        sla     e
        rl      d
        jr      c, 1$
        sla     c
        rl      b
        ret     nc
        ld      a, (hl)
        and     #0x0F
        or      #SHADOW_HIGH
        ld      (hl), a
        ret
1$:     sla     c
        rl      b
        ld      a, (hl)
        and     #0x0F
        ld      (hl), a
        ld      a, (ink_high)
        or      (hl)
        ld      (hl), a
        ret

;; The next pixel into (HL)'s low nibble.
low_pixel:
        sla     e
        rl      d
        jr      c, 1$
        sla     c
        rl      b
        ret     nc
        ld      a, (hl)
        and     #0xF0
        or      #SHADOW_LOW
        ld      (hl), a
        ret
1$:     sla     c
        rl      b
        ld      a, (hl)
        and     #0xF0
        ld      (hl), a
        ld      a, (_blit_ink)
        or      (hl)
        ld      (hl), a
        ret

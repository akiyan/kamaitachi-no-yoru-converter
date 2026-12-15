;; Glyph drawing into a SCREEN5 VRAM page (text.c's draw_glyph draws into page 2; docs/msx.md).
;;
;; Also band_recolor and recolor_table: the text's ink in a box to another colour in place (a choice's cursor).
;;
;; void glyph_blit(void): draws one glyph from its codes in the font (converter/msx/msx_text.glyph_codes,
;; for the glyph's x parity; through the data window from _blit_src): a 2-byte bitmap of the 15 rows drawn,
;; then per row 4 bytes, a 4-bit code a VRAM byte (its 2 pixels' ink, then their shadow). For the colour it
;; first makes CODES (keep, add) per code: keep the nibbles neither covers, add the ink (colour x 0x11) and
;; the shadow (entry 14). For each drawn row it reads min(_blit_n, 8) bytes of VRAM at _blit_addr (+128 a
;; row, in the page _blit_page selects), sets byte = (byte & keep) | add, and writes them back (a ninth
;; byte has nothing: the ink stays left of column 14). Interrupts are off while a row's VRAM address is
;; set and its bytes move (the BIOS frame interrupt reads S#0). Until 2026-11-25 the font's records came
;; with every glyph's masks (814 bytes a glyph, 51 banks; now 128 bytes with the codes).

        .module blit
        .globl  _glyph_blit
        .globl  _blit_addr
        .globl  _blit_n
        .globl  _blit_ink
        .globl  _blit_page
        .globl  _blit_src
        .globl  _band_recolor
        .globl  _blit_rows
        .globl  _recolor_table
        .globl  _blit_code_masks

VDP_DATA = 0x98
VDP_CTRL = 0x99
ROWS = 15
CODES = 0xF100                          ; 16 x (keep, add) for the glyph's colour: free RAM below the stack
CODES_PAGE = 0xF1
RECOLOR = 0xF000                        ; 256-byte table: free RAM above the code in RAM, below the stack

        .area   _DATA
_blit_addr:     .ds 2
_blit_n:        .ds 1
_blit_ink:      .ds 1
_blit_page:     .ds 1                   ; R#14 bits A16-A15 of the page (page 2: 4)
_blit_src:      .ds 2
_blit_rows:     .ds 1
row_src:        .ds 2
rows_left:      .ds 1
colour:         .ds 1
count:          .ds 1                   ; bytes a row: min(_blit_n, 8)
rows_bits:      .ds 2
buf:            .ds 10
line:           .ds 128

        .area   RAMCODE                 ; in RAM (msx_rom.RAM_CODE): bank 0 has no room
_glyph_blit:
        ld      a, (_blit_ink)
        and     #0x0F
        ld      b, a
        rlca
        rlca
        rlca
        rlca
        or      b
        ld      c, a                    ; C: colour x 0x11
        ld      hl, #code_masks         ; CODES for the colour
        ld      de, #CODES
        ld      b, #16
1$:     ld      a, (hl)                 ; keep
        ld      (de), a
        inc     hl
        inc     de
        ld      a, (hl)                 ; ink
        and     c
        inc     hl
        or      (hl)                    ; shadow
        ld      (de), a
        inc     hl
        inc     de
        djnz    1$
        ld      a, (_blit_n)
        cp      #9
        jr      c, 2$
        ld      a, #8
2$:     ld      (count), a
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
        ld      a, (count)
        ld      b, a
        ld      hl, #buf
        ld      c, #VDP_DATA
        inir
        ei

        ld      de, #buf
        ld      a, (count)
        ld      b, a
        ld      hl, (row_src)
pair:
        ld      c, (hl)                 ; two bytes' codes
        inc     hl
        push    hl
        ld      h, #CODES_PAGE
        ld      a, c                    ; the left byte's (high nibble) x 2
        rrca
        rrca
        rrca
        and     #0x1E
        ld      l, a
        ld      a, (de)
        and     (hl)
        inc     l
        or      (hl)
        ld      (de), a
        inc     de
        dec     b
        jr      z, 3$
        ld      a, c                    ; the right byte's (low nibble) x 2
        add     a, a
        and     #0x1E
        ld      l, a
        ld      a, (de)
        and     (hl)
        inc     l
        or      (hl)
        ld      (de), a
        inc     de
        pop     hl
        djnz    pair
        jr      4$
3$:     pop     hl
4$:
        di
        call    write_address
        ld      a, (count)
        ld      b, a
        ld      hl, #buf
        ld      c, #VDP_DATA
        otir
        ei

next_row:
        ld      hl, (row_src)
        ld      de, #4
        add     hl, de
        ld      (row_src), hl
        ld      hl, (_blit_addr)
        ld      de, #128
        add     hl, de
        ld      (_blit_addr), hl
        ld      hl, #rows_left
        dec     (hl)
        jp      nz, row
        ret

;; Per code (left ink, right ink, left shadow, right shadow: bits 3-0): keep, ink mask, shadow (entry 14).
;; In RAM: names.c makes its glyphs without a shadow by keeping the shadow's nibbles here for a while.
_blit_code_masks:
code_masks:
        .db     0xFF,0x00,0x00, 0xF0,0x00,0x0E, 0x0F,0x00,0xE0, 0x00,0x00,0xEE
        .db     0xF0,0x0F,0x00, 0xF0,0x0F,0x00, 0x00,0x0F,0xE0, 0x00,0x0F,0xE0
        .db     0x0F,0xF0,0x00, 0x00,0xF0,0x0E, 0x0F,0xF0,0x00, 0x00,0xF0,0x0E
        .db     0x00,0xFF,0x00, 0x00,0xFF,0x00, 0x00,0xFF,0x00, 0x00,0xFF,0x00

;; void recolor_table(void): the table band_recolor maps bytes with: every nibble of the text's ink
;; (13 or 15) becomes _blit_ink, every other stays.
_recolor_table:
        ld      a, (_blit_ink)
        and     #0x0F
        ld      c, a                    ; C: the colour
        rlca
        rlca
        rlca
        rlca
        ld      b, a                    ; B: the colour in the high nibble
        ld      hl, #RECOLOR
table:
        ld      a, l
        and     #0xF0
        cp      #0xD0
        jr      z, 1$
        cp      #0xF0
        jr      nz, 2$
1$:     ld      a, b
2$:     ld      e, a                    ; E: the new high nibble
        ld      a, l
        and     #0x0F
        cp      #0x0D
        jr      z, 3$
        cp      #0x0F
        jr      nz, 4$
3$:     ld      a, c
4$:     or      e
        ld      (hl), a
        inc     l
        jr      nz, table
        ret

;; void band_recolor(void): every text ink nibble in _blit_rows rows of _blit_n bytes from _blit_addr (in the
;; page _blit_page selects) to the colour of recolor_table: each row is read, mapped through the table and
;; written back (the shadow and the picture stay).
_band_recolor:
        ld      a, (_blit_rows)
        ld      (rows_left), a
band_row:
        di
        call    read_address
        ld      a, (_blit_n)
        ld      b, a
        ld      hl, #line
        ld      c, #VDP_DATA
        inir
        ei

        ld      a, (_blit_n)
        ld      b, a
        ld      hl, #line
        ld      d, #>RECOLOR
band_byte:
        ld      e, (hl)
        ld      a, (de)
        ld      (hl), a
        inc     hl
        djnz    band_byte

        di
        call    write_address
        ld      a, (_blit_n)
        ld      b, a
        ld      hl, #line
        ld      c, #VDP_DATA
        otir
        ei

        ld      hl, (_blit_addr)
        ld      de, #128
        add     hl, de
        ld      (_blit_addr), hl
        ld      a, (rows_left)
        dec     a
        ld      (rows_left), a
        jr      nz, band_row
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

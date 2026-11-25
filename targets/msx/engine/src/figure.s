;; The figures burned into the picture (scene.c; msx_figures; docs/msx.md "人物").
;;
;; fig_apply makes a change of the figures (figures.bin): for each row it lists, the picture's bytes of
;; the row's columns are copied from its record into _fig_buf, the change's bits (the mask after it)
;; burn their pixels through the tables fig_tables made from the picture's burn map (a row of the lens
;; brings its bytes instead: its first column | $80, or one byte to fill with: | $C0), and fig_write puts
;; them into the page _fig_clean names (page 1, the picture behind the text, or the back page a new picture
;; is made in) and, unless _fig_shown is $FF, into that page with the text of page 2 over them (page 2 holds
;; the text alone, 0 elsewhere): a row with text goes into the back page (_fig_back), the VDP lays page 2's
;; row over it (LMMM, TIMP) and, when _fig_shown is not the back page, copies it there (HMMM), so the row
;; shows with its text at once. _fig_top and _fig_end grow to the rows the changes made since the caller set
;; them (scene.c marks those rows of the back page to be copied again).
;;
;; Tables (256 bytes each, free RAM above the code in RAM and below the stack; blit.s has $EB00):
;;   $EC00 the right pixel burned, $ED00 the left, $EE00 both (a byte's 2 mask bits + $EB is its table)
;;   $EF00 per byte of page 2, $F0 / $0F / $FF where its left / right pixel is text

        .module figure
        .globl  _fig_tables
        .globl  _fig_apply
        .globl  _fig_map
        .globl  _fig_buf
        .globl  _fig_shown
        .globl  _fig_clean
        .globl  _fig_top
        .globl  _fig_end
        .globl  _fig_back
        .globl  _fig_bank
        .globl  _fig_at
        .globl  _fig_picture
        .globl  _fig_phase
        .globl  _fig_continue
        .globl  _fig_budget
        .globl  _fig_left
        .globl  _fig_layer
        .globl  _data_bank_now
        .globl  _text_bottom
        .globl  _text_top

VDP_DATA = 0x98
VDP_CTRL = 0x99
TABLES = 0xEB                           ; + the 2 mask bits: the table's page (bits 0: none)
RIGHT = 0xEC
LEFT = 0xED
BOTH = 0xEE
TEXT = 0xEF
PHASES = 8                              ; a change's table: per phase its entries' offset and count (msx_figures)

        .area   _DATA
_fig_map:       .ds 16                  ; the picture's burn map: entry -> entry
_fig_buf:       .ds 128
_fig_shown:     .ds 1                   ; the page with the text over the picture (0, 3), or $FF: none
_fig_clean:     .ds 1                   ; the page of the picture alone (1, or a back page)
_fig_back:      .ds 1                   ; the back page (0, 3): where a row is laid under the text
_fig_top:       .ds 1                   ; the first row the changes made (from $FF)
_fig_end:       .ds 1                   ; and the row after their last (from 0)
_fig_bank:      .ds 1                   ; the change's bank
_fig_at:        .ds 2                   ; and its address in the window
_fig_picture:   .ds 2                   ; the picture's first bank
_fig_phase:     .ds 1                   ; only rows y % 8 == phase (a blind's step); 0xFF all
fig_bits:       .ds 32                  ; the row's bits: a byte per 8-pixel column
fig_count:      .ds 1                   ; SCREEN5 bytes of the row's columns
fig_x0:         .ds 1                   ; the first
fig_y:          .ds 1
_fig_left:                              ; the change's entries still to make (0: done)
rows_left:      .ds 2
_fig_budget:    .ds 1                   ; entries to make before returning (0: all)
_fig_layer:     .ds 1                   ; the rows are the text layer's (page 2; the staff roll), not the picture's
explicit:       .ds 1
text_row:       .ds 128
command:        .ds 15                  ; a VDP command from R#32: SX SY DX DY NX NY (2 bytes each), CLR ARG CMD
pending:        .ds 1                   ; 1: `command` (a row's copy to the shown page) is still to start

        .area   _CODE

;; void fig_tables(void): the burn tables from _fig_map, and the text table.
_fig_tables:
        ld      hl, #RIGHT * 256
1$:     ld      a, l
        and     #0x0F
        call    mapped                  ; A: the right pixel's entry burned
        ld      c, a
        ld      a, l
        and     #0xF0
        or      c
        ld      (hl), a
        inc     l
        jr      nz, 1$
        ld      hl, #LEFT * 256
2$:     ld      a, l
        rrca
        rrca
        rrca
        rrca
        and     #0x0F
        call    mapped
        rlca
        rlca
        rlca
        rlca
        ld      c, a
        ld      a, l
        and     #0x0F
        or      c
        ld      (hl), a
        inc     l
        jr      nz, 2$
        ld      hl, #BOTH * 256
3$:     ld      d, #RIGHT
        ld      e, l
        ld      a, (de)                 ; right burned
        and     #0x0F
        ld      c, a
        ld      d, #LEFT
        ld      a, (de)                 ; left burned
        and     #0xF0
        or      c
        ld      (hl), a
        inc     l
        jr      nz, 3$
        ld      hl, #TEXT * 256
4$:     ld      c, #0
        ld      a, l
        and     #0xF0
        jr      z, 5$
        ld      c, #0xF0
5$:     ld      a, l
        and     #0x0F
        jr      z, 6$
        ld      a, c
        or      #0x0F
        ld      c, a
6$:     ld      (hl), c
        inc     l
        jr      nz, 4$
        ret

;; A (0-15) through _fig_map. Keeps HL.
mapped:
        push    hl
        ld      hl, #_fig_map
        add     a, l
        ld      l, a
        jr      nc, 1$
        inc     h
1$:     ld      a, (hl)
        pop     hl
        ret

;; void fig_apply(void): the change at _fig_at in bank _fig_bank over the picture whose record starts at
;; bank _fig_picture (into _fig_clean, and _fig_shown unless $FF), its rows y % 8 == _fig_phase only unless
;; that is 0xFF (the change's table gives where they are: msx_figures.by_phase).
;; The data window is left on one of the two banks.
_fig_apply:
        call    wait_command            ; the back page's copy (scene.c) may run into these rows
        ld      a, (_fig_bank)
        call    set_bank
        ld      hl, (_fig_at)
        ld      a, (_fig_phase)
        cp      #0xFF
        jr      z, 1$
        push    hl                      ; a blind's step: the phase's entries (msx_figures.by_phase)
        add     a, a
        add     a, a
        add     a, #2
        ld      e, a
        ld      d, #0
        add     hl, de                  ; its offset and count in the table
        ld      e, (hl)
        inc     hl
        ld      d, (hl)
        inc     hl
        ld      c, (hl)
        inc     hl
        ld      b, (hl)
        pop     hl
        add     hl, de
        ld      e, c
        ld      d, b
        jr      2$
1$:     ld      e, (hl)                 ; all the entries: 2 bytes, then past the table
        inc     hl
        ld      d, (hl)
        ld      bc, #PHASES * 4 + 1
        add     hl, bc
2$:     ld      a, d
        or      e
        ret     z
        ld      (rows_left), de
        call    apply_row
        jp      copy_pending            ; the last row's copy to the shown page

;; void fig_continue(void): go on with the change fig_apply left (_fig_left entries at _fig_at, bank
;; _fig_bank), _fig_budget more entries at most.
_fig_continue:
        ld      hl, (rows_left)
        ld      a, h
        or      l
        ret     z
        call    wait_command
        ld      a, (_fig_bank)
        call    set_bank
        ld      hl, (_fig_at)
        call    apply_row
        jp      copy_pending
apply_row:
        ld      a, (hl)
        inc     hl
        ld      (fig_y), a
        push    hl                      ; the rows made: _fig_top, _fig_end
        ld      hl, #_fig_top
        cp      (hl)
        jr      nc, 7$
        ld      (hl), a
7$:     inc     a
        ld      hl, #_fig_end
        cp      (hl)
        jr      c, 8$
        ld      (hl), a
8$:     pop     hl
        ld      a, (hl)
        inc     hl
        ld      (explicit), a           ; bit 7: the row's bytes follow, not bits (bit 6: one, a fill)
        and     #0x3F
        add     a, a
        add     a, a
        ld      (fig_x0), a             ; 4 bytes a column
        ld      a, (hl)
        inc     hl
        ld      c, a
        ld      b, #0
        add     a, a
        add     a, a
        ld      (fig_count), a
        ld      a, (explicit)
        rlca
        jp      nc, bits_row
        rlca
        jr      nc, 4$
        ld      a, (hl)                 ; a fill (a lens): one byte over the columns
        inc     hl
        ld      (_fig_at), hl
        ld      hl, #_fig_buf
        ld      (hl), a
        ld      de, #_fig_buf + 1
        ld      a, (fig_count)
        dec     a
        ld      c, a
        ld      b, #0
        jr      z, 5$
        ldir
5$:     call    write_row
        ld      a, (_fig_bank)
        call    set_bank
        ld      hl, (_fig_at)
        jp      next_row
4$:     ld      a, (fig_count)          ; the row's own bytes (a lens): into _fig_buf, written as they are
        ld      c, a
        ld      de, #_fig_buf
        ldir
        ld      (_fig_at), hl
        call    write_row
        ld      a, (_fig_bank)
        call    set_bank
        ld      hl, (_fig_at)
        jp      next_row
bits_row:
        ld      de, #fig_bits
        ldir                            ; the row's bits
        ld      (_fig_at), hl
        ld      a, (fig_y)              ; the picture's bank of the row
        rlca
        and     #0x01
        ld      e, a
        ld      d, #0
        ld      hl, (_fig_picture)
        add     hl, de
        call    set_bank16
        ld      a, (fig_y)              ; its bytes: $8000 + (row & $7F) x 128 + x0
        and     #0x7F
        srl     a
        ld      h, a
        ld      a, #0
        rra
        ld      l, a
        ld      a, (fig_x0)
        or      l
        ld      l, a
        set     7, h
        ld      de, #_fig_buf
        ld      a, (fig_count)
        ld      c, a
        ld      b, #0
        ldir
        call    burn
        call    fig_write
        ld      a, (_fig_bank)
        call    set_bank
        ld      hl, (_fig_at)
next_row:
        ex      de, hl
        ld      hl, (rows_left)
        dec     hl
        ld      (rows_left), hl
        ld      a, h
        or      l
        ex      de, hl
        ret     z
        ld      a, (_fig_budget)        ; a budget: stop when it is spent (where it goes on: _fig_at)
        or      a
        jp      z, apply_row
        dec     a
        ld      (_fig_budget), a
        jp      nz, apply_row
        ld      (_fig_at), hl
        ret

;; The data window to bank A, or HL (set_bank16), as main.c's data_bank: the low 8 bits to $7000 + the
;; high 4 x $100 (ASCII16-X).
set_bank:
        ld      l, a
        ld      h, #0
set_bank16:
        ld      (_data_bank_now), hl
        ld      a, h
        and     #0x0F
        add     a, #0x70
        ld      h, a
        ld      a, l
        ld      l, #0
        ld      (hl), a
        ret

;; fig_count bytes of _fig_buf burned where fig_bits cover their pixels (2 bits a byte, the left
;; pixel's first).
burn:
        ld      a, (fig_count)
        rrca
        rrca
        and     #0x3F
        ret     z
        ld      b, a                    ; B: columns
        ld      hl, #fig_bits
        ld      de, #_fig_buf
burn_column:
        ld      c, (hl)                 ; C: the column's 8 bits
        inc     hl
        ld      a, c
        or      a
        jr      nz, 2$
        inc     de                      ; nothing burned in these 4 bytes
        inc     de
        inc     de
        inc     de
        djnz    burn_column
        ret
2$:     push    hl
        ld      a, c
        and     #0xC0
        jr      z, 3$
        rlca
        rlca
        add     a, #TABLES
        ld      h, a
        ld      a, (de)
        ld      l, a
        ld      a, (hl)
        ld      (de), a
3$:     inc     de
        ld      a, c
        and     #0x30
        jr      z, 4$
        rrca
        rrca
        rrca
        rrca
        add     a, #TABLES
        ld      h, a
        ld      a, (de)
        ld      l, a
        ld      a, (hl)
        ld      (de), a
4$:     inc     de
        ld      a, c
        and     #0x0C
        jr      z, 5$
        rrca
        rrca
        add     a, #TABLES
        ld      h, a
        ld      a, (de)
        ld      l, a
        ld      a, (hl)
        ld      (de), a
5$:     inc     de
        ld      a, c
        and     #0x03
        jr      z, 6$
        add     a, #TABLES
        ld      h, a
        ld      a, (de)
        ld      l, a
        ld      a, (hl)
        ld      (de), a
6$:     inc     de
        pop     hl
        djnz    burn_column
        ret

;; An explicit row: the picture's (fig_write) or, while _fig_layer, the text layer's (layer_write).
write_row:
        ld      a, (_fig_layer)
        or      a
        jp      z, fig_write

;; fig_count bytes of _fig_buf as the text layer's: into row fig_y from byte fig_x0 of page 2, and over
;; the picture of page 1 into page _fig_shown unless that is $FF.
layer_write:
        di
        ld      a, #2
        call    write_address
        ld      a, (fig_count)
        ld      b, a
        ld      hl, #_fig_buf
        ld      c, #VDP_DATA
        otir
        ei
        ld      a, (_fig_shown)
        cp      #0xFF
        ret     z                       ; page 2 only (the staff roll lays it in the back page)
        di
        ld      a, #1
        call    read_address
        ld      a, (fig_count)
        ld      b, a
        ld      hl, #text_row
        ld      c, #VDP_DATA
        inir
        ei
        ; text_row[i] = v ^ ((v ^ t) & table[t]), v the picture's byte, t the layer's
        ld      a, (fig_count)
        ld      b, a
        ld      hl, #_fig_buf
        ld      de, #text_row
1$:     ld      a, (hl)                 ; t
        or      a
        jr      z, 2$
        push    hl
        ld      l, a
        ld      h, #TEXT
        ld      c, (hl)
        ld      a, (de)                 ; v
        xor     l
        and     c
        ld      c, a
        ld      a, (de)
        xor     c
        ld      (de), a
        pop     hl
2$:     inc     hl
        inc     de
        djnz    1$
        di
        ld      a, (_fig_shown)
        call    write_address
        ld      a, (fig_count)
        ld      b, a
        ld      hl, #text_row
        ld      c, #VDP_DATA
        otir
        ei
        ret

;; fig_count bytes of _fig_buf to row fig_y from byte fig_x0 of page _fig_clean and, unless _fig_shown is
;; $FF, of that page with page 2's text over them: a row from text_top to text_bottom (the text's rows)
;; goes into the back page, the VDP lays page 2's row over it and, unless that is the page shown, copies it
;; there; a row below goes straight in. The copy is started after the next row's bytes are written (or at
;; the end, copy_pending), so the VDP works while the CPU makes that row.
fig_write:
        di
        ld      a, (_fig_clean)
        call    write_address
        call    out_row
        ei
        call    copy_pending
        ld      a, (_fig_shown)
        cp      #0xFF
        ret     z
        ld      a, (fig_y)
        ld      hl, #_text_top
        cp      (hl)
        jr      c, 2$
        ld      hl, #_text_bottom
        cp      (hl)
        jr      c, 1$
2$:     di                              ; no text in this row
        ld      a, (_fig_shown)
        call    write_address
        call    out_row
        ei
        ret
1$:     di
        ld      a, (_fig_back)
        call    write_address
        call    out_row
        ei
        ; LMMM page 2 -> the back page, this row's bytes, TIMP
        ld      a, (fig_x0)
        add     a, a                    ; x = 2 x byte
        ld      l, a
        ld      a, #0
        adc     a, a
        ld      h, a
        ld      (command), hl           ; SX
        ld      (command + 4), hl       ; DX
        ld      a, (fig_y)
        ld      (command + 2), a        ; SY: page 2's row
        ld      a, #2
        ld      (command + 3), a
        ld      a, (fig_y)
        ld      (command + 6), a        ; DY: the back page's row
        ld      a, (_fig_back)
        ld      (command + 7), a
        ld      a, (fig_count)
        add     a, a
        ld      l, a
        ld      a, #0
        adc     a, a
        ld      h, a
        ld      (command + 8), hl       ; NX
        ld      hl, #1
        ld      (command + 10), hl      ; NY
        xor     a
        ld      (command + 12), a
        ld      (command + 13), a
        ld      a, #0x98                ; LMMM, TIMP
        ld      (command + 14), a
        call    issue
        ld      a, (_fig_shown)
        ld      hl, #_fig_back
        cp      (hl)
        ret     z                       ; the back page is the one to show
        ; HMMM the back page -> the shown page, the same box: after the next row (copy_pending)
        ld      a, (_fig_back)
        ld      (command + 3), a        ; SY's page
        ld      a, (_fig_shown)
        ld      (command + 7), a        ; DY's page
        ld      a, #0xD0                ; HMMM
        ld      (command + 14), a
        ld      a, #1
        ld      (pending), a
        ret

;; Start the copy fig_write left at `command`, if any.
copy_pending:
        ld      a, (pending)
        or      a
        ret     z
        xor     a
        ld      (pending), a
        jp      issue

;; fig_count bytes of _fig_buf to the VRAM address set (interrupts off): OUTI from the place in the
;; unrolled run that leaves fig_count of them (16 cycles a byte, OTIR's 21).
out_row:
        ld      a, (fig_count)
        ld      hl, #outs_end
        ld      c, a
        ld      b, #0
        or      a
        sbc     hl, bc
        sbc     hl, bc                  ; 2 bytes an OUTI
        push    hl
        ld      hl, #_fig_buf
        ld      c, #VDP_DATA
        ret                             ; into the run
outs:
        .rept   128
        outi
        .endm
outs_end:
        ret

;; Wait for the VDP's command to end (S#2 bit 0), then start the one at `command` (R#32-R#46).
issue:
        call    wait_command
        di
        ld      a, #32
        out     (VDP_CTRL), a
        ld      a, #0x91                ; R#17: indirect from R#32, auto-increment
        out     (VDP_CTRL), a
        ld      hl, #command
        ld      bc, #(15 << 8) | 0x9B
        otir
        ei
        ret

;; Wait while a VDP command runs (S#2 read with interrupts off; S#0 selected again for the BIOS).
wait_command:
        di
        ld      a, #2
        out     (VDP_CTRL), a
        ld      a, #0x8F
        out     (VDP_CTRL), a
        in      a, (VDP_CTRL)
        ld      b, a
        xor     a
        out     (VDP_CTRL), a
        ld      a, #0x8F
        out     (VDP_CTRL), a
        ei
        rr      b
        jr      c, wait_command
        ret

;; The VRAM address of row fig_y, byte fig_x0, of page A (0-3) to read or write. Interrupts off.
read_address:
        ld      e, #0x00
        jr      set_address
write_address:
        ld      e, #0x40
set_address:
        add     a, a                    ; A16-A15 of the page
        ld      d, a
        ld      a, (fig_y)
        rlca
        and     #0x01                   ; A14: row bit 7
        or      d
        out     (VDP_CTRL), a
        ld      a, #0x8E                ; R#14
        out     (VDP_CTRL), a
        ld      a, (fig_y)
        rrca
        and     #0x80                   ; row bit 0 -> A7
        ld      d, a
        ld      a, (fig_x0)
        or      d
        out     (VDP_CTRL), a           ; A7-A0
        ld      a, (fig_y)
        and     #0x7E
        rrca                            ; row bits 6-1 -> A13-A8
        or      e
        out     (VDP_CTRL), a
        ret

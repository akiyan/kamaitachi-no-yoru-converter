;; The figures over the picture (scene.c; msx_figures; docs/msx.md "人物").
;;
;; fig_apply makes a change of the figures (figures.bin): each entry is a run of 8-pixel columns of a row
;; with the picture's SCREEN5 bytes after the change (its first column | $80), or one byte that fills them
;; (| $C0). The CPU writes them into the page _fig_clean names (page 1, the picture behind the text, or the
;; back page a new picture is made in) straight from the data window, and, unless _fig_shown is $FF, the VDP
;; copies the run's box from there into that page with the text of page 2 over it (page 2 holds the text
;; alone, 0 elsewhere): a row with text into the back page (_fig_back), page 2's row laid over it (LMMM,
;; TIMP) and, when _fig_shown is not the back page, copied there (HMMM); a row below straight into
;; _fig_shown (HMMM). The CPU goes on with the next run meanwhile. _fig_top and _fig_end grow to the rows
;; the changes made since the caller set them (scene.c marks those rows of the back page to be copied
;; again). While _fig_layer, the runs are the staff roll's text layer (layer_write).
;; (2026-11-25: the changes carried the masks' bits, which the CPU burned into the picture's bytes through
;; tables: about 280 cycles a byte, 40 frames for the biggest cel of the cat's leap; now 16 a byte.)
;;
;; Table (256 bytes, free RAM above the code in RAM and below the stack; blit.s has $EB00):
;;   $EF00 per byte of page 2, $F0 / $0F / $FF where its left / right pixel is text

        .module figure
        .globl  _fig_tables
        .globl  _fig_apply
        .globl  _fig_buf
        .globl  _fig_shown
        .globl  _fig_clean
        .globl  _fig_top
        .globl  _fig_end
        .globl  _fig_back
        .globl  _fig_bank
        .globl  _fig_at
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
TEXT = 0xEF
PHASES = 8                              ; a change's table: per phase its entries' offset and count (msx_figures)

        .area   _DATA
_fig_buf:       .ds 128
_fig_shown:     .ds 1                   ; the page with the text over the picture (0, 3), or $FF: none
_fig_clean:     .ds 1                   ; the page of the picture alone (1, or a back page)
_fig_back:      .ds 1                   ; the back page (0, 3): where a row is laid under the text
_fig_top:       .ds 1                   ; the first row the changes made (from $FF)
_fig_end:       .ds 1                   ; and the row after their last (from 0)
_fig_bank:      .ds 1                   ; the change's bank
_fig_at:        .ds 2                   ; and its address in the window
_fig_phase:     .ds 1                   ; only rows y % 8 == phase (a blind's step); 0xFF all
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

        .area   _CODE

;; void fig_tables(void): the text table.
_fig_tables:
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

;; void fig_apply(void): the change (or the part of it) at _fig_at in bank _fig_bank (into _fig_clean, and
;; _fig_shown unless $FF), its rows y % 8 == _fig_phase only unless that is 0xFF (the change's table gives
;; where they are: msx_figures.by_phase). The data window is left on the change's bank.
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
        jp      wait_command            ; the last row's copies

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
        jp      wait_command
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
        ld      a, (hl)                 ; its first column | $80 (| $40: one byte fills them)
        inc     hl
        ld      (explicit), a
        and     #0x3F
        add     a, a
        add     a, a
        ld      (fig_x0), a             ; 4 bytes a column
        ld      a, (hl)                 ; the columns
        inc     hl
        add     a, a
        add     a, a
        ld      (fig_count), a
        ld      a, (_fig_layer)
        or      a
        jr      nz, layer_row
        ld      a, (_fig_clean)         ; into the picture's page, straight from the window
        di
        call    write_address
        ld      a, (explicit)
        and     #0x40
        jr      nz, 1$
        call    out_from_hl             ; HL past the bytes
        jr      2$
1$:     ld      a, (fig_count)          ; a fill
        ld      b, a
        ld      a, (hl)
        inc     hl
3$:     out     (VDP_DATA), a
        djnz    3$
2$:     ei
        push    hl
        call    propagate
        pop     hl
        jr      next_row
layer_row:                              ; the text layer's (the staff roll): into _fig_buf for layer_write
        ld      a, (explicit)
        and     #0x40
        jr      nz, 4$
        ld      a, (fig_count)
        ld      c, a
        ld      b, #0
        ld      de, #_fig_buf
        ldir
        jr      5$
4$:     ld      a, (hl)                 ; a fill
        inc     hl
        push    hl
        ld      hl, #_fig_buf
        ld      (hl), a
        ld      de, #_fig_buf + 1
        ld      a, (fig_count)
        dec     a
        jr      z, 6$
        ld      c, a
        ld      b, #0
        ldir
6$:     pop     hl
5$:     ld      (_fig_at), hl
        call    layer_write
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

;; The run just written (row fig_y, fig_count bytes from byte fig_x0) from page _fig_clean into page
;; _fig_shown unless that is $FF, by the VDP (one command after another; the CPU goes on): a row from
;; text_top to text_bottom (the text's rows) into the back page, page 2's row laid over it (LMMM, TIMP) and,
;; unless the back page is the one to show, copied there; a row below straight in.
propagate:
        ld      a, (_fig_shown)
        cp      #0xFF
        ret     z
        ld      a, (fig_x0)             ; the box: x = 2 x byte
        add     a, a
        ld      l, a
        ld      a, #0
        adc     a, a
        ld      h, a
        ld      (command), hl           ; SX
        ld      (command + 4), hl       ; DX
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
        ld      (command + 12), a       ; CLR
        ld      (command + 13), a       ; ARG
        ld      a, (fig_y)
        ld      (command + 2), a        ; SY's row
        ld      (command + 6), a        ; DY's row
        ld      hl, #_text_top
        cp      (hl)
        jr      c, 1$
        ld      hl, #_text_bottom
        cp      (hl)
        jr      c, 2$
1$:     ld      a, (_fig_shown)         ; no text: straight into the page
        jr      copy_box
2$:     ld      a, (_fig_back)
        call    copy_box                ; into the back page
        ld      a, #2
        ld      (command + 3), a        ; page 2's row over it
        ld      a, #0x98                ; LMMM, TIMP
        ld      (command + 14), a
        call    issue
        ld      a, (_fig_shown)
        ld      hl, #_fig_back
        cp      (hl)
        ret     z                       ; the back page is the one to show
        ld      a, (_fig_back)
        ld      (command + 3), a        ; the back page's row into the shown page
        ld      a, (_fig_shown)
        ld      (command + 7), a
        ld      a, #0xD0                ; HMMM
        ld      (command + 14), a
        jp      issue

;; HMMM the box from page _fig_clean into page A.
copy_box:
        ld      (command + 7), a        ; DY's page
        ld      a, (_fig_clean)
        ld      (command + 3), a        ; SY's page
        ld      a, #0xD0                ; HMMM
        ld      (command + 14), a
        jp      issue

;; fig_count bytes from HL to the VRAM address set (interrupts off), HL past them: OUTI from the place in
;; the unrolled run that leaves fig_count of them (16 cycles a byte, OTIR's 21).
out_from_hl:
        ex      de, hl
        ld      a, (fig_count)
        ld      hl, #outs_end
        ld      c, a
        ld      b, #0
        or      a
        sbc     hl, bc
        sbc     hl, bc                  ; 2 bytes an OUTI
        push    hl
        ex      de, hl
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

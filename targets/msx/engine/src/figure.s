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
;; again).
;; (2026-11-25: the changes carried the masks' bits, which the CPU burned into the picture's bytes through
;; tables: about 280 cycles a byte, 40 frames for the biggest cel of the cat's leap; now 16 a byte.)


        .module figure
        .globl  _fig_apply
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
        .globl  _data_bank_now
        .globl  _text_bottom
        .globl  _text_top
        .globl  _text_right

VDP_DATA = 0x98
VDP_CTRL = 0x99
PHASES = 8                              ; a change's table: per phase its entries' offset and count (msx_figures)

        .area   _DATA
_fig_shown:     .ds 1                   ; the page with the text over the picture (0, 3), or $FF: none
_fig_clean:     .ds 1                   ; the page of the picture alone (1, or a back page)
_fig_back:      .ds 1                   ; the back page (0, 3): where a row is laid under the text
_fig_top:       .ds 1                   ; the first row the changes made (from $FF)
_fig_end:       .ds 1                   ; and the row after their last (from 0)
_fig_bank:      .ds 2                   ; the change's bank (the figures may be above bank 255)
_fig_at:        .ds 2                   ; and its address in the window
_fig_phase:     .ds 1                   ; only rows y % 8 == phase (a blind's step); 0xFF all
fig_count:      .ds 1                   ; SCREEN5 bytes of the row's columns
fig_x0:         .ds 1                   ; the first
fig_y:          .ds 1
_fig_left:                              ; the change's entries still to make (0: done)
rows_left:      .ds 2
_fig_budget:    .ds 1                   ; entries to make before returning (0: all)
explicit:       .ds 1
command:        .ds 15                  ; a VDP command from R#32: SX SY DX DY NX NY (2 bytes each), CLR ARG CMD

        .area   RAMCODE                 ; in RAM (msx_rom.RAM_CODE): bank 0 has no room

;; void fig_apply(void): the change (or the part of it) at _fig_at in bank _fig_bank (into _fig_clean, and
;; _fig_shown unless $FF), its rows y % 8 == _fig_phase only unless that is 0xFF (the change's table gives
;; where they are: msx_figures.by_phase). The data window is left on the change's bank.
_fig_apply:
        call    wait_command            ; the back page's copy (scene.c) may run into these rows
        ld      hl, (_fig_bank)
        call    set_bank16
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
        ld      hl, (_fig_bank)
        call    set_bank16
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
        ld      a, (_fig_clean)         ; into the picture's page, straight from the window
        di
        call    write_address
        ld      a, (explicit)
        and     #0x40
        jr      nz, 1$
        call    unpack_from_hl          ; HL past the bytes' codes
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

;; The data window to bank HL, as far.s's data_bank: the low 8 bits to $7000 + the high 4 x $100 (ASCII16-X).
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

;; The run just written (row fig_y, fig_count bytes from byte fig_x0) from page _fig_clean into page
;; _fig_shown unless that is $FF, by the VDP (one command after another; the CPU goes on). Where the row has
;; text (_text_right: the byte after the row's text, 0 for none; text.c) the part of the run under it goes
;; into the back page, page 2's row is laid over it (LMMM, TIMP) and, unless the back page is the one to
;; show, it is copied there; the rest goes straight in. (2026-11-26: every row from text_top to text_bottom
;; went the long way, also the rows between the text's lines and the columns right of its end: a blind of a
;; large figure under a page of text took twice the source's time.)
propagate:
        ld      a, (_fig_shown)
        cp      #0xFF
        ret     z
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
        jr      c, plain
        ld      hl, #_text_bottom
        cp      (hl)
        jr      nc, plain
        ld      l, a
        ld      h, #0
        ld      de, #_text_right
        add     hl, de
        ld      b, (hl)                 ; B: the byte after the row's text
        ld      a, (fig_x0)
        cp      b
        jr      nc, plain               ; the run is right of the text
        ld      c, a                    ; C: the run's first byte
        ld      a, (fig_count)
        add     a, c                    ; the byte after the run (128 at most)
        cp      b
        jr      c, 1$
        jr      z, 1$
        push    af                      ; the run goes on past the text: under it first, then the rest
        push    bc
        ld      a, b
        sub     c
        ld      e, a
        ld      a, c
        call    set_box
        call    under_text
        pop     bc
        pop     af
        sub     b
        ld      e, a
        ld      a, b
        call    set_box
        ld      a, (_fig_shown)
        jr      copy_box
1$:     ld      a, (fig_count)
        ld      e, a
        ld      a, c
        call    set_box
        jr      under_text
plain:
        ld      a, (fig_count)
        ld      e, a
        ld      a, (fig_x0)
        call    set_box
        ld      a, (_fig_shown)         ; no text: straight into the page
        jr      copy_box

;; The box's columns: E bytes from byte A (SX, DX and NX in pixels).
set_box:
        add     a, a
        ld      l, a
        ld      a, #0
        adc     a, a
        ld      h, a
        ld      (command), hl           ; SX
        ld      (command + 4), hl       ; DX
        ld      a, e
        add     a, a
        ld      l, a
        ld      a, #0
        adc     a, a
        ld      h, a
        ld      (command + 8), hl       ; NX
        ret

;; The box under the text: into the back page, page 2's row over it, and into the shown page.
under_text:
        ld      a, (_fig_back)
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
;; fig_count bytes from the codes at HL (msx_runs: $00-$7F n: n + 1 bytes as they are; $80-$FD n: the next byte
;; n - $80 + 3 times) to the VRAM address set, each code by a jump into the chains below (OUTI, 18 cycles a byte
;; with the M1 waits; OUT (C),A and a NOP, 19); HL past the codes. (Until 2026-12-10 the bytes were there as
;; they are: outs alone.) The VDP drops a write that comes too soon after the last: OUT (C),A after OUT (C),A,
;; 14 cycles apart, lost a byte of a few fills in openMSX (2026-12-10: way 20's stairs, rows a byte off).
unpack_from_hl:
        push    ix
        ld      a, (fig_count)
        ld      d, a                    ; D: the bytes left
1$:     ld      a, (hl)
        inc     hl
        cp      #0x80
        jr      nc, 2$
        inc     a                       ; a literal: A bytes
        ld      e, a
        neg
        ld      c, a
        ld      b, #0xFF                ; BC = -A
        ld      ix, #outs_end
        add     ix, bc
        add     ix, bc                  ; 2 bytes an OUTI
        ld      c, #VDP_DATA
        call    jp_ix
        jr      3$
2$:     sub     #0x80 - 3               ; a fill: the next byte A times
        ld      e, a
        neg
        ld      c, a
        ld      b, #0xFF
        ld      ix, #fills_end
        add     ix, bc
        add     ix, bc
        add     ix, bc                  ; 3 bytes an OUT (C),A and its NOP
        ld      c, #VDP_DATA
        ld      a, (hl)
        inc     hl
        call    jp_ix
3$:     ld      a, d
        sub     e
        ld      d, a
        jr      nz, 1$
        pop     ix
        ret
jp_ix:  jp      (ix)
outs:
        .rept   128
        outi
        .endm
outs_end:
        ret
fills:
        .rept   128
        out     (c), a
        nop                             ; the VDP's time between writes, as OUTI's
        .endm
fills_end:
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

;; The VRAM address of row fig_y, byte fig_x0, of page A (0-3) to write. Interrupts off.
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

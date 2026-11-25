;; The curtains' snow, a frame (particles.c's particles_frame calls particles_move with the data window on
;; the particles' bank; msx_particles.py has the source's rules): every particle takes the next word of its
;; motion list (past a list's end, a random list's first), adds it and $00FF to its position (y << 8 | x:
;; x - 1 and y + 1 by x's borrow), starts again at a free spot of the window past the room's edges, and its
;; sprite's attributes go to VRAM $7600 (its line, x, its tile's pattern). Interrupts are off meanwhile (the
;; VDP's address). RAM code. (2026-11-25: the same in C took a fifth of a frame and made the curtain scene's
;; glyphs take 2-3 frames each.)

        .module particles_s
        .globl  _particles_move
        .globl  _particle
        .globl  _particle_count
        .globl  _particle_words
        .globl  _particle_starts
        .globl  _particle_masks
        .globl  _particle_seed
        .globl  _frames

VDP_DATA = 0x98
VDP_CTRL = 0x99
CROP_TOP = 6                            ; msx_picture.CROP_TOP: the source's line y is the MSX's y - 6
HIDDEN = 212                            ; below the 212 lines (216 would end the list)

        .area   _DATA
left:   .ds 1

        .area   RAMCODE

;; particle: x, y, at (the next word of its list, 2 bytes), tile (particles.c's struct particle)
_particles_move:
        di
        ld      a, #1                   ; VRAM $7600: A16-A14 = 001
        out     (VDP_CTRL), a
        ld      a, #0x8E
        out     (VDP_CTRL), a
        xor     a
        out     (VDP_CTRL), a
        ld      a, #0x40 | 0x36
        out     (VDP_CTRL), a
        ld      a, (_particle_count)
        ld      (left), a
        ld      hl, #_particle
particle:
        inc     hl
        inc     hl                      ; HL: at
1$:     ld      e, (hl)
        inc     hl
        ld      d, (hl)
        ex      de, hl
        add     hl, hl
        ld      bc, (_particle_words)
        add     hl, bc
        ld      c, (hl)
        inc     hl
        ld      b, (hl)                 ; BC: the word
        ex      de, hl                  ; HL: at's high byte
        ld      a, b
        xor     #0x80
        or      c
        jr      nz, 2$
        call    random                  ; a list's end: a random list's first word
        ld      a, e
        and     #7
        add     a, a
        push    hl
        ld      e, a
        ld      d, #0
        ld      hl, (_particle_starts)
        add     hl, de
        ld      e, (hl)
        inc     hl
        ld      d, (hl)
        pop     hl
        ld      (hl), d
        dec     hl
        ld      (hl), e
        jr      1$
2$:     dec     hl                      ; at + 1
        inc     (hl)
        jr      nz, 3$
        inc     hl
        inc     (hl)
        dec     hl
3$:     dec     hl
        dec     hl                      ; HL: x
        ld      a, (hl)
        add     a, c                    ; + the word
        ld      e, a
        inc     hl
        ld      a, (hl)
        adc     a, b
        ld      d, a
        ld      a, e                    ; + $00FF
        add     a, #0xFF
        ld      e, a
        ld      a, d
        adc     a, #0
        ld      d, a                    ; E: x, D: y; HL: y
        ; again past the right edge, the bed's edge (x < $40 and y + x / 2 >= $C0) or y >= $E0, and by
        ; chance from y >= $C0
        ld      a, e
        cp      #0xF0
        jr      nc, 6$
        cp      #0x40
        jr      nc, 4$
        srl     a                       ; y + x / 2, rounded up
        adc     a, d
        jr      c, 5$
        cp      #0xC0
        jr      c, 7$
        jr      5$
4$:     ld      a, d
        cp      #0xC0
        jr      c, 7$
5$:     ld      a, d
        cp      #0xE0
        jr      nc, 6$
        push    de
        call    random
        ld      a, e
        pop     de
        rlca
        jr      nc, 7$
6$:     dec     hl
        call    spawn
        jr      8$
7$:     ld      (hl), d
        dec     hl
        ld      (hl), e
8$:     inc     hl                      ; HL: y. The sprite: Y = y - CROP_TOP (it shows on Y + 1: the
        ld      a, (hl)                 ; source's y + 1, as its sprites show a line lower), X, the tile
        sub     #CROP_TOP
        cp      #212
        jr      c, 9$
        ld      a, #HIDDEN
9$:     out     (VDP_DATA), a
        dec     hl
        ld      a, (hl)
        out     (VDP_DATA), a
        ld      de, #4
        add     hl, de
        ld      a, (hl)
        out     (VDP_DATA), a
        xor     a
        out     (VDP_DATA), a
        inc     hl                      ; the next particle
        ld      a, (left)
        dec     a
        ld      (left), a
        jp      nz, particle
        ei
        ret

;; The particle at HL (its x) at a free spot of the window ($03:D5C4): r = a random number & $0FFF, again
;; while r >= $0C00 or the spawn masks' word r >> 4 has bit 15 - (r & 15); x = (r & $3F) + $80,
;; y = ((r >> 6) & $3F) + $70; the tile by the frame count. Keeps HL.
spawn:
        push    hl
1$:     call    random
        ld      a, d
        and     #0x0F
        cp      #0x0C
        jr      nc, 1$
        ld      d, a                    ; DE: r
        push    de
        ld      a, e                    ; the word r >> 4 (at most $BF)
        rrca
        rrca
        rrca
        rrca
        and     #0x0F
        ld      l, a
        ld      a, d
        rlca
        rlca
        rlca
        rlca
        or      l
        ld      l, a
        ld      h, #0
        add     hl, hl
        ld      bc, (_particle_masks)
        add     hl, bc
        ld      c, (hl)
        inc     hl
        ld      b, (hl)
        pop     de
        ld      a, e                    ; bit 15 - n: the high byte's bit 7 - n, or the low byte's 7 - (n - 8)
        and     #15
        cp      #8
        jr      nc, 2$
        ld      h, b
        jr      3$
2$:     sub     #8
        ld      h, c
3$:     inc     a
        ld      l, a
        ld      a, h
4$:     rlca                            ; bit 7 - m into the carry after m + 1 turns
        dec     l
        jr      nz, 4$
        jr      c, 1$
        pop     hl
        push    hl
        ld      a, e
        and     #0x3F
        add     a, #0x80
        ld      (hl), a                 ; x
        inc     hl
        ld      a, e
        rlca
        rlca
        and     #3
        ld      c, a
        ld      a, d
        add     a, a
        add     a, a
        or      c
        and     #0x3F
        add     a, #0x70
        ld      (hl), a                 ; y
        inc     hl
        inc     hl
        inc     hl
        ld      a, (_frames)
        and     #0x0E
        rrca
        ld      (hl), a                 ; the tile
        pop     hl
        ret

;; DE: the next number of a 16-bit xorshift (7, 9, 8; J. Metcalf's Z80 form). Keeps HL.
random:
        push    hl
        ld      hl, (_particle_seed)
        ld      a, h
        rra
        ld      a, l
        rra
        xor     h
        ld      h, a
        ld      a, l
        rra
        ld      a, h
        rra
        xor     l
        ld      l, a
        xor     h
        ld      h, a
        ld      (_particle_seed), hl
        ex      de, hl
        pop     hl
        ret

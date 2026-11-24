;; MSX-MUSIC access (docs/msx.md): finding the FM unit, enabling an FM-PAC, and OPLL writes.
;;
;; unsigned char fm_find(void): looks through every slot (expanded ones too) for the MSX-MUSIC ID
;; at $4018: "APRLOPLL" (built-in MSX-MUSIC, always on) or "PAC2OPLL" (an FM-PAC, whose I/O ports
;; answer only after bit 0 of $7FF6 is set: its own BIOS would do that, but the game's cartridge
;; starts first and never returns). Returns the slot ID (F000SSPP) and sets _fm_kind (1 built-in,
;; 2 FM-PAC), or returns 0xFF with _fm_kind 0. An FM-PAC is enabled. The BIOS's RDSLT / WRSLT read
;; and write the other slot from page 0, so the game in page 1 stays where it is.
;;
;; void opll_write(void): writes _opll_value to OPLL register _opll_reg (I/O $7C/$7D), keeping the
;; chip's minimum times between writes on a 3.58 MHz Z80 (12 cycles after the address, 84 after the
;; data). Callers keep interrupts in mind: the frame interrupt writes the OPLL too.

        .module fm
        .globl  _fm_find
        .globl  _fm_kind
        .globl  _fm_slot
        .globl  _opll_write
        .globl  _opll_reg
        .globl  _opll_value

RDSLT   = 0x000C
WRSLT   = 0x0014
EXPTBL  = 0xFCC1

        .area   _DATA
_fm_kind:       .ds 1
_fm_slot:       .ds 1
_opll_reg:      .ds 1
_opll_value:    .ds 1
slot:           .ds 1
probe:          .ds 1
primary:        .ds 1
secondary:      .ds 1
id:             .ds 8

        .area   _CODE
_fm_find:
        xor     a
        ld      (_fm_kind), a
        ld      (primary), a
1$:     ld      a, (primary)
        ld      c, a
        ld      b, #0
        ld      hl, #EXPTBL
        add     hl, bc
        ld      a, (hl)
        and     #0x80
        or      c
        ld      (slot), a               ; primary, with the expanded flag
        xor     a
        ld      (secondary), a
2$:     ld      a, (secondary)
        rlca
        rlca
        ld      b, a
        ld      a, (slot)
        or      b
        call    check_slot
        jr      c, found
        ld      a, (slot)
        and     #0x80
        jr      z, 3$                   ; not expanded: one slot only
        ld      a, (secondary)
        inc     a
        ld      (secondary), a
        cp      #4
        jr      c, 2$
3$:     ld      a, (primary)
        inc     a
        ld      (primary), a
        cp      #4
        jr      c, 1$
        ei
        ld      a, #0xFF
        ld      (_fm_slot), a
        ret
found:
        ld      (_fm_slot), a
        ld      a, (_fm_kind)
        cp      #2
        jr      nz, 4$
        ld      a, (_fm_slot)           ; FM-PAC: enable its I/O ports
        ld      hl, #0x7FF6
        ld      e, #0x01
        call    WRSLT
4$:     ei
        ld      a, (_fm_slot)
        ret

;; A = slot ID. Carry set, _fm_kind set and A = the slot ID when the slot holds MSX-MUSIC.
check_slot:
        ld      (probe), a
        ld      hl, #0x4018
        ld      de, #id
        ld      b, #8
5$:     push    bc
        push    de
        push    hl
        ld      a, (probe)
        call    RDSLT                   ; keeps HL only
        pop     hl
        pop     de
        pop     bc
        ld      (de), a
        inc     de
        inc     hl
        djnz    5$
        ld      hl, #id + 4
        ld      de, #opll_id
        call    same4
        jr      nz, 6$
        ld      hl, #id
        ld      de, #pac_id
        call    same4
        ld      a, #1                   ; built-in
        jr      nz, 7$
        ld      a, #2                   ; FM-PAC
7$:     ld      (_fm_kind), a
        ld      a, (probe)
        scf
        ret
6$:     or      a                       ; no carry
        ret

;; Z when the 4 bytes at HL and DE are the same.
same4:
        ld      b, #4
8$:     ld      a, (de)
        cp      (hl)
        ret     nz
        inc     hl
        inc     de
        djnz    8$
        ret

opll_id: .ascii "OPLL"
pac_id:  .ascii "PAC2"

_opll_write:
        ld      a, (_opll_reg)
        out     (0x7C), a
        ex      (sp), hl                ; at least 12 cycles before the data
        ex      (sp), hl
        ld      a, (_opll_value)
        out     (0x7D), a
        ld      a, #5                   ; at least 84 cycles before the next write
9$:     dec     a
        jr      nz, 9$
        ex      (sp), hl
        ex      (sp), hl
        ret

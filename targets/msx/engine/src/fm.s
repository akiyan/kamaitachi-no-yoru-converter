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
        .globl  _slot_read
        .globl  _slot_write
        .globl  _slot_addr
        .globl  _slot_value
        .globl  _sram_copy
        .globl  _copy_src
        .globl  _copy_dst
        .globl  _copy_len
        .globl  _rom_slot

RDSLT   = 0x000C
WRSLT   = 0x0014
ENASLT  = 0x0024
EXPTBL  = 0xFCC1

        .area   _DATA
_fm_kind:       .ds 1
_fm_slot:       .ds 1
_opll_reg:      .ds 1
_opll_value:    .ds 1
_slot_addr:     .ds 2
_slot_value:    .ds 1
_copy_src:      .ds 2
_copy_dst:      .ds 2
_copy_len:      .ds 2
ram_copy:       .ds 64                  ; copy_code (about 45 bytes)
ram_ready:      .ds 1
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

;; unsigned char slot_read(void): the byte at _slot_addr in the FM unit's slot (_fm_slot), through
;; the BIOS's RDSLT (page 1 of that slot for the moment, from page 0).
_slot_read:
        ld      a, (_fm_slot)
        ld      hl, (_slot_addr)
        call    RDSLT
        ei
        ret

;; void slot_write(void): writes _slot_value to _slot_addr in the FM unit's slot (WRSLT).
_slot_write:
        ld      a, (_slot_value)
        ld      e, a
        ld      a, (_fm_slot)
        ld      hl, (_slot_addr)
        call    WRSLT
        ei
        ret

;; void sram_copy(void): copies _copy_len bytes from _copy_src to _copy_dst with the FM-PAC's SRAM
;; open in page 1 ($4000-$5FFD): one side is the SRAM, the other RAM (page 3). The game's code is
;; in page 1 too, so the copy runs from RAM (copy_code is copied there the first time) with
;; interrupts off (the frame hook jumps into page 1), and gives page 1 back to the game's slot.
_sram_copy:
        ld      a, (ram_ready)
        or      a
        jr      nz, 1$
        ld      hl, #copy_code
        ld      de, #ram_copy
        ld      bc, #copy_end - copy_code
        ldir
        ld      a, #1
        ld      (ram_ready), a
1$:     jp      ram_copy

;; Copied to RAM: no jumps inside, only absolute addresses of RAM and the BIOS.
copy_code:
        di
        ld      a, (_fm_slot)
        ld      h, #0x40
        call    ENASLT                  ; page 1: the FM-PAC
        ld      a, #0x4D
        ld      (0x5FFE), a
        ld      a, #0x69
        ld      (0x5FFF), a
        ld      hl, (_copy_src)
        ld      de, (_copy_dst)
        ld      bc, (_copy_len)
        ldir
        xor     a
        ld      (0x5FFE), a             ; SRAM closed
        ld      a, (_rom_slot)
        ld      h, #0x40
        call    ENASLT                  ; page 1: the game again
        ei
        ret
copy_end:

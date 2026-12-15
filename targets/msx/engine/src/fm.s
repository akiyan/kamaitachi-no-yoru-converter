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
EXPTBL  = 0xFCC1
SLTTBL  = 0xFCC5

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
slot:           .ds 1
probe:          .ds 1
primary:        .ds 1
secondary:      .ds 1
id:             .ds 8

        .area   RAMCODE                 ; in RAM (msx_rom.RAM_CODE): bank 0 has no room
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
;; in page 1 too, so the copy is in RAM (msx_rom.RAM_CODE; either code bank calls it), with
;; interrupts off (the frame hook jumps into page 1), and gives page 1 back to the game's slot.
;; The caller shows this code's ROM image (the bank RAMCODE_BANK) in the data window: page1 runs from there.
        .area   RAMCODE
_sram_copy:
        di
        ld      a, (_fm_slot)
        call    page1                   ; page 1: the FM-PAC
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
        call    page1                   ; page 1: the game again
        ei
        ret

;; A = a slot ID (F000SSPP): shows that slot in page 1, as the BIOS's ENASLT would. Not through ENASLT:
;; C-BIOS 0.29a's (and its master's) gives page 3 the old page 3's primary slot ORed with the target's while
;; it writes the secondary register, so with RAM in primary slot 3 it sets slot 3's register and cannot
;; open subslots 1-3 of slots 1 and 2 (an FM-PAC in 2-1 kept no bookmark). Writing a slot's secondary
;; register ($FFFF) needs that slot in page 3, which takes RAM, this code and the stack away, so slot1 runs
;; from this code's copy in the data window (page 2 of the cartridge): it changes page 1's bits of the
;; register only, and page 2 stays whichever slot shares the primary. Interrupts must be off.
page1:
        ld      hl, #slot1
        ld      de, #s_RAMCODE          ; RAM_CODE: main.c copies $8000 of the bank RAMCODE_BANK there
        or      a
        sbc     hl, de
        set     7, h                    ; HL = $8000 + slot1 - RAM_CODE (the code in RAM is below 8 KB)
        jp      (hl)                    ; slot1 returns to page1's caller

;; Position-independent (relative jumps, no address of its own): it runs at $8000 + its offset. Keeps SLTTBL
;; (EXPTBL + 4, the BIOS's copy of each primary slot's secondary register) as ENASLT does. No stack while
;; page 3 is not RAM.
slot1:
        ld      d, a                    ; D = the slot ID
        and     #0x03
        ld      e, a                    ; E = its primary slot
        in      a, (0xA8)
        ld      c, a                    ; C = the primary slot register now
        bit     7, d
        jr      z, 10$                  ; not expanded: the primary slot only
        ld      a, e
        rrca
        rrca
        ld      b, a                    ; B = PP000000
        ld      a, c
        and     #0x3F
        or      b
        out     (0xA8), a               ; page 3: that primary slot (no RAM, no stack)
        ld      a, (0xFFFF)
        cpl                             ; the secondary register reads back inverted
        and     #0xF3                   ; pages 0, 2 and 3 keep their secondary slots
        ld      b, a
        ld      a, d
        and     #0x0C                   ; page 1's: SS << 2
        or      b
        ld      (0xFFFF), a
        ld      b, a
        ld      a, c
        out     (0xA8), a               ; page 3: RAM again
        ld      hl, #SLTTBL
        ld      d, #0
        add     hl, de
        ld      (hl), b
10$:    ld      a, e
        rlca
        rlca
        ld      b, a                    ; B = 0000PP00
        ld      a, c
        and     #0xF3
        or      b
        out     (0xA8), a               ; page 1: that primary slot
        ret
        .area   RAMCODE                 ; in RAM (msx_rom.RAM_CODE): bank 0 has no room

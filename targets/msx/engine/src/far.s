;; MSX runtime: the second code bank (docs/msx.md, "ROMの構成").
;;
;; Bank 0 (page 1) is full, so the code that runs only before the story or rarely (msx_rom.BANK1_C_SOURCES)
;; is linked for page 1 too, in the ROM's bank CODE1_BANK (1). Its functions that other code calls, and the
;; functions of bank 0 it calls, are __banked: SDCC calls them through ___sdcc_bcall_ehl (E: the bank, HL: the
;; function), which shows the bank in page 1 and puts the caller's back after. This code and what both banks
;; call without it (the VDP, the data window, the keys) are in RAM.
;;
;; _code_bank_now mirrors page 1's register ($6000), written before it: a frame interrupt between the two
;; sets the register to the new bank when it returns, as the code it interrupted is about to.

        .module far
        .globl  ___sdcc_bcall_ehl
        .globl  _vblank_hook
        .globl  _vblank
        .globl  _data_bank
        .globl  _data_bank_now
        .globl  _code_bank_now

CODE_REGISTER = 0x6000

        .area   _DATA
_code_bank_now: .ds 1                   ; the bank in page 1 (0, 1 or 2: msx_rom.CODE_BANKS)

        .area   RAMCODE

;; ld e, #bank / ld hl, #function / call ___sdcc_bcall_ehl (SDCC's own stack: the caller's bank in one
;; byte under the return address, which a __banked function counts on).
___sdcc_bcall_ehl:
        ld      a, (_code_bank_now)
        push    af
        inc     sp
        call    1$
        dec     sp
        pop     bc                      ; B: the caller's bank
        push    af
        ld      a, b
        ld      (_code_bank_now), a
        ld      (CODE_REGISTER), a
        pop     af
        ret
1$:     ld      a, e
        ld      (_code_bank_now), a
        ld      (CODE_REGISTER), a
        jp      (hl)

;; H.TIMI: the frame interrupt's code is in bank 0, whatever page 1 shows.
_vblank_hook:
        ld      a, (_code_bank_now)
        push    af
        xor     a
        ld      (_code_bank_now), a
        ld      (CODE_REGISTER), a
        call    _vblank
        pop     af
        ld      (_code_bank_now), a
        ld      (CODE_REGISTER), a
        ret

;; void data_bank(unsigned int bank): the data window (page 2) to that bank: its low 8 bits to $7000 + the
;; high 4 x $100 (ASCII16-X). _data_bank_now mirrors the register, written first (as _code_bank_now).
_data_bank:
        ld      (_data_bank_now), hl
        ld      a, h
        and     #0x0F
        or      #0x70
        ld      h, a
        ld      a, l
        ld      l, #0
        ld      (hl), a
        ret

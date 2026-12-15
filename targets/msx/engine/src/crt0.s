;; MSX2 start-up for an ASCII16-X MegaROM (docs/msx.md; openMSX knows it by the signature at $4010).
;;
;; The BIOS finds the "AB" header at $4000 and calls INIT with page 1 on the
;; cartridge, page 0 on the main ROM, pages 2-3 on RAM. INIT:
;; - refuses MSX1 machines (SCREEN5 needs the V9938),
;; - selects the cartridge's slot for page 2 too, so the data window ($8000-$BFFF, ASCII16-X register
;;   $7000 + the bank's high 4 bits x $100) reads the ROM. Not through the BIOS's ENASLT: C-BIOS 0.29a's
;;   writes slot 3's secondary register when RAM is in primary slot 3, so a cartridge in subslot 1-3 of
;;   slot 1 or 2 would get the window in subslot 0 (fm.s's slot1 has the same code for page 1),
;; - maps bank 0 to page 1 and bank 1 to page 2,
;; - zeroes SDCC's variables, copies its initialised data, hooks H.TIMI for the frame count and
;;   calls main() with interrupts on. It never returns to the BIOS.
;;
;; Bank 0 (page 1) holds the header and the code that is always there; it must end below $8000. The frame
;; interrupt enters through far.s's hook in RAM, which shows bank 0 in page 1 first (far.s: the second code
;; bank); main() copies the code in RAM there before the first ei.

        .module crt0
        .globl  _main
        .globl  _vblank_hook
        .globl  _rom_slot
        .globl  l__INITIALIZER
        .globl  s__INITIALIZED
        .globl  s__INITIALIZER
        .globl  s__DATA
        .globl  l__DATA

RSLREG  = 0x0138
MSXVER  = 0x002D
EXPTBL  = 0xFCC1
SLTTBL  = 0xFCC5
H_TIMI  = 0xFD9F

        .area   _HEADER (ABS)
        .org    0x4000
        .db     0x41, 0x42              ; "AB"
        .dw     init
        .dw     0, 0, 0
        .dw     0, 0, 0
        .ascii  "ASCII16X"              ; the mapper's signature (openMSX RomFactory)

        .area   _CODE
        .area   _HOME                   ; SDCC's library code: with the rest of the code in bank 0
        .area   _INITIALIZER
        .area   _GSINIT
        .area   _GSFINAL
        .area   _DATA
        .area   _INITIALIZED
        .area   _BSS
        .area   _HEAP

        .area   _DATA
_rom_slot:      .ds 1

        .area   _CODE
init:
        di
        ld      sp, #0xF380             ; below the system work area
        ld      a, (MSXVER)
        or      a
        jp      z, unsupported          ; MSX1: no V9938

        ;; Slot ID of page 1 (the cartridge): F000SSPP
        call    RSLREG
        rrca
        rrca
        and     #0x03                   ; primary slot of page 1
        ld      c, a
        ld      b, #0
        ld      hl, #EXPTBL
        add     hl, bc
        ld      a, (hl)
        and     #0x80                   ; expanded?
        jr      z, 1$
        or      c
        ld      c, a
        inc     hl                      ; SLTTBL = EXPTBL + 4
        inc     hl
        inc     hl
        inc     hl
        ld      a, (hl)
        and     #0x0C                   ; secondary slot of page 1
        or      c
1$:     or      c
        push    af                      ; the slot ID, stored once the variables are zeroed

        ;; Page 2: the same slot. An expanded slot's secondary register ($FFFF) answers only with that slot
        ;; in page 3, where RAM and the stack are: this code is in page 1, whose bits stay, and uses no stack
        ;; meanwhile. Keeps SLTTBL as ENASLT does.
        ld      d, a                    ; D = the slot ID
        and     #0x03
        ld      e, a                    ; E = its primary slot
        in      a, (0xA8)
        ld      c, a                    ; C = the primary slot register now
        bit     7, d
        jr      z, 2$
        ld      a, e
        rrca
        rrca
        ld      b, a                    ; B = PP000000
        ld      a, c
        and     #0x3F
        or      b
        out     (0xA8), a               ; page 3: that primary slot (no RAM)
        ld      a, (0xFFFF)
        cpl                             ; the secondary register reads back inverted
        and     #0xCF                   ; pages 0, 1 and 3 keep their secondary slots
        ld      b, a
        ld      a, d
        rlca
        rlca
        and     #0x30                   ; page 2's: SS << 4
        or      b
        ld      (0xFFFF), a
        ld      b, a
        ld      a, c
        out     (0xA8), a               ; page 3: RAM again
        ld      hl, #SLTTBL
        ld      d, #0
        add     hl, de
        ld      (hl), b
2$:     ld      a, e
        rrca
        rrca
        rrca
        rrca
        ld      b, a                    ; B = 00PP0000
        ld      a, c
        and     #0xCF
        or      b
        out     (0xA8), a               ; page 2: that primary slot

        xor     a
        ld      (0x6000), a             ; page 1 <- bank 0 (code)
        inc     a
        ld      (0x7000), a             ; page 2 <- bank 1 (first data bank)

        ;; zero the variables without an initial value (_DATA), then copy the initialised ones
        ld      bc, #l__DATA
        ld      a, b
        or      a, c
        jr      z, 3$
        ld      hl, #s__DATA
        ld      (hl), #0
        dec     bc
        ld      a, b
        or      a, c
        jr      z, 3$
        ld      de, #s__DATA + 1
        ldir
3$:
        pop     af
        ld      (_rom_slot), a          ; for code that lends page 1 to another slot (fm.s)
        call    gsinit

        ;; H.TIMI: jp _vblank_hook (the BIOS saves the registers before the hook)
        ld      a, #0xC3
        ld      (H_TIMI), a
        ld      hl, #_vblank_hook
        ld      (H_TIMI + 1), hl
        ld      a, #0xC9
        ld      (H_TIMI + 3), a
        ld      (H_TIMI + 4), a

        call    _main
hang:
        halt
        jr      hang

unsupported:
        halt
        jr      unsupported

        .area   _GSINIT
gsinit:
        ld      bc, #l__INITIALIZER
        ld      a, b
        or      a, c
        jr      z, 2$
        ld      de, #s__INITIALIZED
        ld      hl, #s__INITIALIZER
        ldir
2$:
        .area   _GSFINAL
        ret

;; unsigned char msx_stick(void): the cursor keys' direction, else joystick 1's (BIOS GTSTCK: 0 none,
;; 1 up, then clockwise to 8 up-left). In RAM, as the next two: both code banks call them.
        .area   RAMCODE
        .globl  _msx_stick
GTSTCK  = 0x00D5
_msx_stick:
        di
        xor     a
        call    GTSTCK
        or      a
        jr      nz, 2$
        ld      a, #1
        call    GTSTCK
2$:     ei
        ret

;; unsigned char msx_cancel(void): ESC or joystick 1 button B held (BIOS SNSMAT row 7 bit 2, GTTRIG 3)
        .area   RAMCODE
        .globl  _msx_cancel
SNSMAT  = 0x0141
_msx_cancel:
        di
        ld      a, #7
        call    SNSMAT
        cpl
        and     #4
        jr      nz, 3$
        ld      a, #3
        call    GTTRIG
3$:     ei
        ret

;; unsigned char msx_trigger(void): space or joystick 1 button A held (BIOS GTTRIG)
        .area   RAMCODE
        .globl  _msx_trigger
GTTRIG  = 0x00D8
_msx_trigger:                           ; interrupts off: the frame interrupt writes the PSG
        di
        xor     a
        call    GTTRIG
        or      a
        jr      nz, 1$
        ld      a, #1
        call    GTTRIG
1$:     ei
        ret

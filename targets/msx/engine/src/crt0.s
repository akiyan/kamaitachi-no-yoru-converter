;; MSX turbo R start-up for an ASCII16 MegaROM (docs/msx.md).
;;
;; The BIOS finds the "AB" header at $4000 and calls INIT with page 1 on the
;; cartridge, page 0 on the main ROM, pages 2-3 on RAM. INIT:
;; - refuses machines older than turbo R (the runtime is built for the R800),
;; - switches to the R800 in ROM mode (CHGCPU),
;; - selects the cartridge's slot for page 2 too (ENASLT), so the data window
;;   ($8000-$BFFF, ASCII16 register $7000) reads the ROM,
;; - maps bank 0 to page 1 and bank 1 to page 2,
;; - copies SDCC's initialised data, hooks H.TIMI for the frame count and
;;   calls main() with interrupts on. It never returns to the BIOS.
;;
;; Bank 0 (page 1) holds the header and all code; it must end below $8000.

        .module crt0
        .globl  _main
        .globl  _vblank
        .globl  l__INITIALIZER
        .globl  s__INITIALIZED
        .globl  s__INITIALIZER

CHGCPU  = 0x0180
RSLREG  = 0x0138
ENASLT  = 0x0024
MSXVER  = 0x002D
EXPTBL  = 0xFCC1
H_TIMI  = 0xFD9F

        .area   _HEADER (ABS)
        .org    0x4000
        .db     0x41, 0x42              ; "AB"
        .dw     init
        .dw     0, 0, 0
        .dw     0, 0, 0

        .area   _CODE
        .area   _INITIALIZER
        .area   _GSINIT
        .area   _GSFINAL
        .area   _DATA
        .area   _INITIALIZED
        .area   _BSS
        .area   _HEAP

        .area   _CODE
init:
        di
        ld      sp, #0xF380             ; below the system work area
        ld      a, (MSXVER)
        cp      #3
        jr      c, unsupported          ; 3 = turbo R
        ld      a, #0x81                ; R800 ROM mode, update the LED
        call    CHGCPU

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
        ld      h, #0x80                ; page 2
        call    ENASLT
        di

        xor     a
        ld      (0x6000), a             ; page 1 <- bank 0 (code)
        inc     a
        ld      (0x7000), a             ; page 2 <- bank 1 (first data bank)

        call    gsinit

        ;; H.TIMI: jp _vblank (the BIOS saves the registers before the hook)
        ld      a, #0xC3
        ld      (H_TIMI), a
        ld      hl, #_vblank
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

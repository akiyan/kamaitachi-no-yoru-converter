;; Start-up and MSX-MUSIC access for the MSX2 music player (build.py and msx_player.py).
;;
;; The player's own cartridge, so that a song can be heard on the MSX's chips with a meter a channel,
;; as the Mega Drive's XGM player and the Game Gear's player do (2026-11-28, the user asked for one
;; before the listening comparisons). It is not the game's runtime: it plays from a list of songs.
;;
;; The ROM is an ASCII16-X MegaROM, as the game's is (openMSX knows it by the signature at $4010):
;; bank 0 is the code in page 1 ($4000-$7FFF), and the song's stream sits in the banks from 1, switched
;; into page 2 ($8000-$BFFF) by writing the bank to $7000. INIT:
;; - refuses MSX1 machines (the SCREEN 5 display uses the V9938),
;; - selects the cartridge's slot for page 2, so the data window reads the ROM (not through the BIOS's
;;   ENASLT, which C-BIOS 0.29a gets wrong for subslots 1-3: the game's crt0.s does the same),
;; - zeroes SDCC's variables and copies its initialised data,
;; - hooks H.TIMI for the song's frame, and calls main() with interrupts on.
;;
;; fm_find and opll_write are the engine's (targets/msx/engine/src/fm.s in the converter), kept here in
;; the code area instead of RAM: the player has room. An FM-PAC answers its I/O ports only after bit 0
;; of $7FF6 is set, which its own BIOS would do if a cartridge had not started first.

        .module player
        .globl  _main
        .globl  _music_frame
        .globl  _fm_find
        .globl  _fm_kind
        .globl  _opll_write
        .globl  _opll_reg
        .globl  _opll_value
        .globl  _bank_apply
        .globl  _bank_want
        .globl  _vdp_text
        .globl  _vram_put
        .globl  _vram_at
        .globl  _vram_src
        .globl  _vram_len
        .globl  _vdp_screen1
        .globl  _vdp_screen5
        .globl  _vdp_rect
        .globl  _rect_x
        .globl  _rect_y
        .globl  _rect_w
        .globl  _rect_h
        .globl  _rect_colour
        .globl  _rect_command
        .globl  _vdp_copy
        .globl  _copy_sx
        .globl  _copy_sy
        .globl  _copy_dir
        .globl  _copy_command
        .globl  _font_copy
        .globl  _font
        .globl  _palette_set
        .globl  _palette_src
        .globl  _vram_write
        .globl  _vram_page
        .globl  _keys_row
        .globl  _keys_read
        .globl  l__INITIALIZER
        .globl  s__INITIALIZED
        .globl  s__INITIALIZER
        .globl  s__DATA
        .globl  l__DATA

RSLREG  = 0x0138
RDSLT   = 0x000C
WRSLT   = 0x0014
MSXVER  = 0x002D
EXPTBL  = 0xFCC1
SLTTBL  = 0xFCC5
H_TIMI  = 0xFD9F
INITXT  = 0x006C
LDIRVM  = 0x005C
CHGMOD  = 0x005F
SNSMAT  = 0x0141
CGTABL  = 0x0004                ; the pointer to the BIOS's 8 x 8 font
BANK_REG = 0x7000               ; ASCII16(-X): the bank in page 2

        .area   _HEADER (ABS)
        .org    0x4000
        .db     0x41, 0x42              ; "AB"
        .dw     init
        .dw     0, 0, 0
        .dw     0, 0, 0
        .ascii  "ASCII16X"              ; the mapper's signature (openMSX RomFactory)

        .area   _CODE
        .area   _HOME
        .area   _INITIALIZER
        .area   _GSINIT
        .area   _GSFINAL
        .area   _DATA
        .area   _INITIALIZED
        .area   _BSS
        .area   _HEAP

        .area   _DATA
_fm_kind:       .ds 1
_opll_reg:      .ds 1
_opll_value:    .ds 1
_bank_want:     .ds 1
_vram_at:       .ds 2
_vram_src:      .ds 2
_vram_len:      .ds 1
_vram_page:     .ds 1
_keys_row:      .ds 1
_rect_x:        .ds 2               ; vdp_rect's rectangle and colour, in the order of R#36-R#44
_rect_y:        .ds 2
_rect_w:        .ds 2
_rect_h:        .ds 2
_rect_colour:   .ds 1
_rect_command:  .ds 1
_copy_sx:       .ds 2               ; vdp_copy's source (R#32-R#35), then it takes _rect_x... as the target
_copy_sy:       .ds 2
_copy_dir:      .ds 1
_copy_command:  .ds 1
_palette_src:   .ds 2
_font:          .ds 2048            ; the BIOS's font, copied (font_copy): SCREEN 5 has no characters
slot:           .ds 1
primary:        .ds 1
secondary:      .ds 1
probe:          .ds 1
id:             .ds 8

        .area   _CODE
init:
        di
        ld      sp, #0xF380             ; below the system work area
        ld      a, (MSXVER)
        or      a
        jp      z, unsupported          ; MSX1

        ;; The slot of page 1 (the cartridge), as the BIOS left it: F000SSPP
        call    RSLREG
        rrca
        rrca
        and     #0x03
        ld      c, a
        ld      b, #0
        ld      hl, #EXPTBL
        add     hl, bc
        ld      a, (hl)
        and     #0x80
        or      c
        ld      c, a
        inc     hl
        inc     hl
        inc     hl
        inc     hl                      ; SLTTBL = EXPTBL+4: the secondary slot registers' copies
        ld      a, c
        and     #0x80
        jr      z, page1_plain
        ld      a, (hl)                 ; not $FFFF: that is the register of page 3's slot (RAM)
        and     #0x0C                   ; page 1's secondary slot
        or      c
        ld      c, a
page1_plain:
        ld      a, c
        ld      (slot), a

        ;; Page 2 on the same slot, so that $8000-$BFFF reads the cartridge. An expanded slot's secondary
        ;; register ($FFFF) answers only with that slot in page 3, where RAM and the stack are: this code is in
        ;; page 1, whose bits stay, and uses no stack meanwhile. Keeps SLTTBL as ENASLT does.
        ld      d, a                    ; D = the slot ID
        and     #0x03
        ld      e, a                    ; E = its primary slot
        in      a, (0xA8)
        ld      c, a                    ; C = the primary slot register now
        bit     7, d
        jr      z, page2_primary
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
page2_primary:
        ld      a, e
        rrca
        rrca
        rrca
        rrca
        ld      b, a                    ; B = 00PP0000
        ld      a, c
        and     #0xCF
        or      b
        out     (0xA8), a               ; page 2: that primary slot

        ;; Bank 0 in page 1 is where the BIOS left it; bank 1 into page 2
        ld      a, #1
        ld      (#BANK_REG), a

        ;; SDCC: zero the variables, then copy the initialised ones
        ld      hl, #s__DATA
        ld      bc, #l__DATA
        ld      a, b
        or      c
        jr      z, data_done
        ld      (hl), #0
        dec     bc
        ld      a, b
        or      c
        jr      z, data_done
        ld      d, h
        ld      e, l
        inc     de
        ldir
data_done:
        ld      bc, #l__INITIALIZER
        ld      a, b
        or      c
        jr      z, init_done
        ld      de, #s__INITIALIZED
        ld      hl, #s__INITIALIZER
        ldir
init_done:
        ;; The song's frame on the BIOS's timer interrupt
        ld      a, #0xC3                ; jp
        ld      (H_TIMI), a
        ld      hl, #timi
        ld      (H_TIMI + 1), hl
        ei
        call    _main
stop:   halt
        jr      stop

unsupported:
        ld      a, #1
        ld      (_fm_kind), a           ; nothing to play on: the caller never runs
        jr      stop

timi:
        push    af
        push    bc
        push    de
        push    hl
        push    iy
        call    _music_frame
        pop     iy
        pop     hl
        pop     de
        pop     bc
        pop     af
        ret

;; void bank_apply(void): the bank in _bank_want into page 2. Every call from C goes through a global
;; instead of an argument, so that the player does not depend on SDCC's calling convention.
_bank_apply:
        ld      a, (_bank_want)
        ld      (#BANK_REG), a
        ret

;; void vdp_text(void): the BIOS's INITXT (40 x 24 text, the name table at $0000 of VRAM).
_vdp_text:
        push    iy
        call    INITXT
        pop     iy
        ret

;; void vram_put(void): _vram_len bytes from _vram_src to VRAM address _vram_at (the BIOS's LDIRVM).
_vram_put:
        push    iy
        ld      hl, (_vram_src)
        ld      de, (_vram_at)
        ld      bc, (_vram_len)
        call    LDIRVM
        pop     iy
        ret

;; void opll_write(void): _opll_value to register _opll_reg, keeping the chip's minimum times
;; (12 cycles after the address, 84 after the data on a 3.58 MHz Z80).
_opll_write:
        ld      a, (_opll_reg)
        out     (#0x7C), a
        ld      a, (_opll_value)
        push    af
        pop     af
        push    af
        pop     af
        out     (#0x7D), a
        push    af
        pop     af
        push    af
        pop     af
        push    af
        pop     af
        push    af
        pop     af
        push    af
        pop     af
        push    af
        pop     af
        push    af
        pop     af
        ret

;; void vdp_screen1(void): the BIOS's CHGMOD 1 (32 x 24 characters, the name table at $1800, the
;; patterns at $0000 and a colour a group of eight character codes at $2000), and then what the
;; player draws with: character 1 as a solid block (its meter) and the colours of the groups.
;; A line of characters is a handful of bytes, where the keyboards of the first version were pixels.
_vdp_screen1:
        push    iy
        ld      a, #1
        call    CHGMOD
        pop     iy
        ;; the border, so that it does not cut the screen out of the picture
        ld      a, #0x04
        out     (#0x99), a
        ld      a, #0x80 + 7
        out     (#0x99), a
        ret

;; void vdp_screen5(void): the BIOS's CHGMOD 5 (256 x 212 dots of 16 colours, 128 bytes a line, page 0
;; shown), the border black. The MGSP-like screen of 2026-12-13 (keyboards and meters) is drawn there.
_vdp_screen5:
        push    iy
        ld      a, #5
        call    CHGMOD
        pop     iy
        xor     a
        out     (#0x99), a
        ld      a, #0x80 + 7
        out     (#0x99), a
        ret

;; void palette_set(void): the 16 colours at _palette_src (two bytes each: 0RRR0BBB, 00000GGG) into the
;; V9938's palette (R#16 = 0, then port $9A).
_palette_set:
        di
        xor     a
        out     (#0x99), a
        ld      a, #0x80 + 16
        out     (#0x99), a
        ld      hl, (_palette_src)
        ld      b, #32
        ld      c, #0x9A
        otir
        ei
        ret

;; void font_copy(void): the BIOS's 8 x 8 font (CGTABL) into _font, 256 characters.
_font_copy:
        ld      hl, (CGTABL)
        ld      de, #_font
        ld      bc, #2048
        ldir
        ret

;; void vdp_rect(void): the V9938 fills the rectangle at (_rect_x, _rect_y), _rect_w by _rect_h dots, with
;; _rect_colour (LMMV, $80: low four bits; HMMV, $C0: both nibbles, even x and width). The eleven
;; registers go in one run through R#17's auto-increment and port $9B, once the command engine is free.
_vdp_rect:
        call    wait_ce
        ld      a, #36
        out     (#0x99), a
        ld      a, #0x80 + 17
        out     (#0x99), a
        ld      c, #0x9B
        ld      hl, #_rect_x
        outi                            ; R#36 DXL
        outi                            ; R#37 DXH
        outi                            ; R#38 DYL
        outi                            ; R#39 DYH
        outi                            ; R#40 NXL
        outi                            ; R#41 NXH
        outi                            ; R#42 NYL
        outi                            ; R#43 NYH
        outi                            ; R#44 colour
        xor     a
        out     (#0x9B), a              ; R#45 ARG: page 0, rightwards, downwards
        ld      a, (_rect_command)
        out     (#0x9B), a              ; R#46 LMMV or HMMV
        ei
        ret

;; void vdp_copy(void): the V9938 copies the _rect_w by _rect_h dots at (_copy_sx, _copy_sy) to (_rect_x,
;; _rect_y) (LMMM, $90, or HMMM, $D0 for whole bytes). y can address another VRAM page (256 dots a page).
;; The direction is normally rightwards/downwards; scrolling the list downward in VRAM copies upwards.
_vdp_copy:
        call    wait_ce
        ld      a, #32
        out     (#0x99), a
        ld      a, #0x80 + 17
        out     (#0x99), a
        ld      c, #0x9B
        ld      hl, #_copy_sx
        outi                            ; R#32 SXL
        outi                            ; R#33 SXH
        outi                            ; R#34 SYL
        outi                            ; R#35 SYH
        ld      hl, #_rect_x
        outi                            ; R#36 DXL
        outi                            ; R#37 DXH
        outi                            ; R#38 DYL
        outi                            ; R#39 DYH
        outi                            ; R#40 NXL
        outi                            ; R#41 NXH
        outi                            ; R#42 NYL
        outi                            ; R#43 NYH
        xor     a
        out     (#0x9B), a              ; R#44 colour (unused)
        ld      a, (_copy_dir)
        out     (#0x9B), a              ; R#45 ARG: rightwards, downwards or upwards
        ld      a, (_copy_command)
        out     (#0x9B), a              ; R#46 LMMM or HMMM
        ei
        ret

;; The command engine free (S#2 bit 0); returns with interrupts off, which the caller turns back on after
;; its own VDP access. Each look at S#2 is made with interrupts off (the BIOS's interrupt reads S#0, which
;; would set R#15 back under it: 2026-11-28), but they are on between the looks: holding them off for the
;; whole wait lost the frame interrupts while the screen was drawn, and with them the song's frames - an
;; album's next song started 1.6 s late after the MGSP-like screen's redraw (2026-12-13).
wait_ce:
        di
        ld      a, #2
        out     (#0x99), a
        ld      a, #0x80 + 15
        out     (#0x99), a
        in      a, (#0x99)
        ld      b, a
        xor     a
        out     (#0x99), a
        ld      a, #0x80 + 15
        out     (#0x99), a
        bit     0, b
        ret     z
        ei
        jr      wait_ce

;; void vram_write(void): _vram_len (1-128) bytes from _vram_src to _vram_at of VRAM page _vram_page.
;; The page is the VRAM address's bit 15-16 (SCREEN5 pages are 32 KiB).
;; Interrupts stay off from the address through this run of bytes, so the BIOS's interrupt does not
;; interrupt the VDP access. Wait for any outstanding command before starting the transfer.
_vram_write:
        call    wait_ce
        call    set_write
        ld      hl, (_vram_src)
        ld      a, (_vram_len)
        ld      b, a
        ld      c, #0x98
        otir
        ei
        ret

;; The VRAM write address: _vram_at inside the page _vram_page (A14-16 through the BIOS's NSETWR).
;; Written through the ports, not the BIOS's NSETWR: under C-BIOS that call sets the address one byte
;; on, so everything the player drew sat a character to the right and the tables it writes at a set
;; address landed in the wrong place altogether (2026-11-28). The caller holds interrupts off.
;; R#14 takes VRAM bits 14-16 (the page is bit 15-16), then the latch takes the low fourteen with
;; bit 6 of the high byte for writing.
set_write:
        ld      hl, (_vram_at)
        ld      a, h
        rlca
        rlca
        and     #0x03                   ; VRAM bits 14-15 of _vram_at
        ld      c, a
        ld      a, (_vram_page)
        add     a, a                    ; the page is VRAM bit 15-16
        or      c
        and     #0x07
        out     (#0x99), a
        ld      a, #0x80 + 14
        out     (#0x99), a
        ld      a, l
        out     (#0x99), a
        ld      a, h
        and     #0x3F
        or      #0x40                   ; write
        out     (#0x99), a
        ret

;; unsigned char keys_read(void): the BIOS's SNSMAT for the row in _keys_row (a bit is 0 while held).
_keys_read:
        push    iy
        ld      a, (_keys_row)
        call    SNSMAT
        pop     iy
        ld      l, a
        ret

;; unsigned char fm_find(void): the slot of the MSX-MUSIC, or 0xFF; sets _fm_kind (1 built-in, 2 FM-PAC)
;; and enables an FM-PAC. The BIOS's RDSLT reads another slot from page 0, so the player stays in page 1.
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
        ld      (slot), a
        xor     a
        ld      (secondary), a
2$:     ld      a, (slot)
        and     #0x80
        ld      a, (slot)
        jr      z, 3$                   ; not expanded: the secondary slot stays 0
        ld      a, (secondary)          ; expanded: ExxxSSPP with this secondary slot
        rlca
        rlca
        ld      b, a
        ld      a, (slot)
        and     #0x8F
        or      b
3$:     ld      (probe), a
        ;; read the eight bytes of the ID at $4018
        ld      hl, #0x4018
        ld      de, #id
        ld      b, #8
4$:     push    bc
        push    de
        push    hl
        ld      a, (probe)
        call    RDSLT
        pop     hl
        pop     de
        ld      (de), a
        inc     de
        inc     hl
        pop     bc
        dec     b
        jr      nz, 4$
        ;; "APRLOPLL" (built-in) or "PAC2OPLL" (FM-PAC)?
        ld      hl, #id
        ld      de, #apr
        call    same8
        jr      z, 5$
        ld      hl, #id
        ld      de, #pac
        call    same8
        jr      nz, 6$
        ;; an FM-PAC: set bit 0 of $7FF6 in its slot
        ld      a, (probe)
        ld      hl, #0x7FF6
        ld      e, #0x01
        push    af
        call    WRSLT
        pop     af
        ld      a, #2
        ld      (_fm_kind), a
        jr      7$
5$:     ld      a, #1
        ld      (_fm_kind), a
7$:     ld      a, (probe)
        ld      l, a
        ret
6$:     ;; the next slot
        ld      a, (slot)
        and     #0x80
        jr      z, 8$
        ld      a, (secondary)
        inc     a
        ld      (secondary), a
        cp      #4
        jp      c, 2$
8$:     ld      a, (primary)
        inc     a
        ld      (primary), a
        cp      #4
        jp      c, 1$
        ld      l, #0xFF
        ret

;; eight bytes at HL against DE
same8:
        ld      b, #8
9$:     ld      a, (de)
        cp      (hl)
        ret     nz
        inc     hl
        inc     de
        dec     b
        jr      nz, 9$
        xor     a
        ret

apr:    .ascii  "APRLOPLL"
pac:    .ascii  "PAC2OPLL"

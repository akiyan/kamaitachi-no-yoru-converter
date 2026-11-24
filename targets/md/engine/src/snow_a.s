// The snow's bigger flakes (main.c PORT_FLAKES, scripts/snow_flake_tables.py): draws every flake's
// pixels into the 96x64 snow pattern's tiles in RAM.
//
// void portFlakesBlit(u8 *tiles, const PortFlake *flakes, u16 count, const u8 *shapes,
//                     const u16 *xtab, const u16 *ytab, u16 offX, u16 offY, u16 heavy)
//
// A flake's centre is its position (sixteenths of a pixel) plus the layer's offset, wrapped once.
// The shape block (64 bytes, picked by PortFlake.shape) starts with the pixel count; each pixel
// gives its doubled x and y from the centre, which index the tables around the centre's entries.
// xtab + ytab is the pixel's byte, doubled, with the odd x (the low nibble) in bit 0.
// heavy != 0 ORs the shade into the nibble (the forest's 1, 3, 7); else the nibble keeps the
// brighter of the pattern's and the flake's (the pension's 1, 2, 3).
//
// Registers: d0 scratch, d1 shapes, d2 pixel index, d3 byte, d4 pixels left, d5 offX:offY,
// d6 the light pass's byte, d7 flakes left; a0 tiles, a1 flake, a2 shape pixels,
// a3 &xtab[centre], a4 &ytab[centre], a5 xtab, a6 ytab.

#include "asm_mac.i"

#define FLAKE_Y         2
#define FLAKE_SHAPE     8
#define FLAKE_SIZE      10
#define PATTERN_W       96
#define PATTERN_H       64
#define MARGIN_BYTES    4           // the tables' 2 entries before x = 0 and y = 0

// a3, a4: the centre's table entries; a2: the first pixel; d4: pixels - 1.
.macro flake_centre
    move.w  (%a1),%d0
    lsr.w   #4,%d0
    swap    %d5                     // offX
    add.w   %d5,%d0
    cmpi.w  #PATTERN_W,%d0
    jcs     1f
    subi.w  #PATTERN_W,%d0
1:  add.w   %d0,%d0
    lea     MARGIN_BYTES(%a5,%d0.w),%a3
    move.w  FLAKE_Y(%a1),%d0
    lsr.w   #4,%d0
    swap    %d5                     // offY
    add.w   %d5,%d0
    cmpi.w  #PATTERN_H,%d0
    jcs     2f
    subi.w  #PATTERN_H,%d0
2:  add.w   %d0,%d0
    lea     MARGIN_BYTES(%a6,%d0.w),%a4
    moveq   #0,%d0
    move.b  FLAKE_SHAPE(%a1),%d0
    lsl.w   #6,%d0
    movea.l %d1,%a2
    adda.w  %d0,%a2
    moveq   #0,%d4
    move.b  (%a2),%d4
    addq.l  #4,%a2
    subq.w  #1,%d4
.endm

// d3: the pixel's byte; the carry: the low nibble.
.macro pixel_byte
    move.b  (%a2)+,%d2
    ext.w   %d2
    move.w  (%a3,%d2.w),%d3
    move.b  (%a2)+,%d2
    ext.w   %d2
    add.w   (%a4,%d2.w),%d3
    lsr.w   #1,%d3
.endm

func portFlakesBlit
    movem.l %d2-%d7/%a2-%a6,-(%sp)  // 11 registers: the arguments start at 48(sp)
    move.l  48(%sp),%a0
    move.l  52(%sp),%a1
    move.w  58(%sp),%d7
    move.l  60(%sp),%d1
    move.l  64(%sp),%a5
    move.l  68(%sp),%a6
    move.w  74(%sp),%d5
    swap    %d5
    move.w  78(%sp),%d5
    subq.w  #1,%d7
    jmi     .Ldone
    tst.w   82(%sp)
    jeq     .Llight

.Lheavy:
    flake_centre
.Lheavy_px:
    pixel_byte
    jcs     1f
    move.b  (%a2),%d2               // shade << 4
    or.b    %d2,(%a0,%d3.w)
    addq.l  #2,%a2
    dbra    %d4,.Lheavy_px
    jra     2f
1:  move.b  1(%a2),%d2              // shade
    or.b    %d2,(%a0,%d3.w)
    addq.l  #2,%a2
    dbra    %d4,.Lheavy_px
2:  lea     FLAKE_SIZE(%a1),%a1
    dbra    %d7,.Lheavy
    jra     .Ldone

.Llight:
    flake_centre
.Llight_px:
    pixel_byte
    jcs     1f
    move.b  (%a0,%d3.w),%d6
    move.b  %d6,%d2
    andi.b  #0xF0,%d2
    cmp.b   (%a2),%d2
    jcc     3f                      // the pattern's pixel is as bright
    andi.b  #0x0F,%d6
    or.b    (%a2),%d6
    move.b  %d6,(%a0,%d3.w)
    jra     3f
1:  move.b  (%a0,%d3.w),%d6
    move.b  %d6,%d2
    andi.b  #0x0F,%d2
    cmp.b   1(%a2),%d2
    jcc     3f
    andi.b  #0xF0,%d6
    or.b    1(%a2),%d6
    move.b  %d6,(%a0,%d3.w)
3:  addq.l  #2,%a2
    dbra    %d4,.Llight_px
    lea     FLAKE_SIZE(%a1),%a1
    dbra    %d7,.Llight

.Ldone:
    movem.l (%sp)+,%d2-%d7/%a2-%a6
    rts

// A glyph's rows into the text area's 4bpp mirror (textfb.c blitGlyph), a tile row (8 pixels, a
// long) at a time. textfb.c's portGlyphRows for the host is the reference this follows.
//
// void portGlyphRows(const u16 *ink, u32 *line, u16 shift, u16 shadows, u32 inkColor, const s16 *steps)
//
// ink: the glyph's 14 rows of ink, bit 15 the left pixel (bold already widened). line: the long of
// the first row in the tile of the left pixel. shift: the left pixel's place in that tile. shadows:
// 0xFFFF draws shadows, 0 none. inkColor: the ink's index in every nibble. steps: the bytes from each
// row's long to the next row's. After the 14 rows comes the shadow of the last.
//
// A row's shadow is its ink one pixel right, and the row above and one right, where there is no ink.
// The ink goes over anything; the shadow gives 14 only where the area is still empty (0).
//
// Registers: d0, d1, d4, d5, d7 scratch; d2 the row's ink and d3 its shadow, each turned so that a
// tile's byte comes to the low byte in turn; d6 inkColor; a0 ink; a1 line; a2 tfbSpreadPixels (a
// byte of pixels to a long of nibbles, 15 each); a3 steps; a4 the end of the ink; a5 the row above.

#include "asm_mac.i"

#define ARGS        44                  // 10 registers and the return address
#define ARG_SHIFT   (ARGS + 10)
#define ARG_SHADOWS (ARGS + 14)

// The tile at disp(a1) for the next byte of d2 and d3.
.macro tile disp
    rol.l   #8,%d2
    rol.l   #8,%d3
    move.b  %d2,%d1
    or.b    %d3,%d1
    jeq     .Lnext\@                    // nothing of the glyph in this tile on this row
    moveq   #0,%d4
    move.b  %d2,%d4
    add.w   %d4,%d4
    add.w   %d4,%d4
    move.l  0(%a2,%d4.w),%d4            // the ink's nibbles
    moveq   #0,%d1
    move.b  %d3,%d1
    add.w   %d1,%d1
    add.w   %d1,%d1
    move.l  0(%a2,%d1.w),%d1
    andi.l  #0xEEEEEEEE,%d1             // 14 on the shadow's
    move.l  \disp(%a1),%d5
    jne     .Ldrawn\@
    and.l   %d6,%d4                     // an empty tile row: the ink and the shadow as they are
    or.l    %d4,%d1
    move.l  %d1,\disp(%a1)
    jra     .Lnext\@
.Ldrawn\@:
    move.l  %d5,%d7                     // the drawn nibbles: a bit for each ...
    lsr.l   #1,%d7
    or.l    %d5,%d7
    move.l  %d7,%d0
    lsr.l   #2,%d0
    or.l    %d0,%d7
    andi.l  #0x11111111,%d7
    move.l  %d7,%d0                     // ... spread to its four
    lsl.l   #4,%d0
    sub.l   %d7,%d0
    not.l   %d0
    and.l   %d0,%d1                     // the shadow only where nothing is drawn
    or.l    %d1,%d5
    move.l  %d4,%d0
    not.l   %d0
    and.l   %d0,%d5
    and.l   %d6,%d4                     // the ink over anything
    or.l    %d4,%d5
    move.l  %d5,\disp(%a1)
.Lnext\@:
.endm

// The row whose ink is in d2.w.
.macro row
    move.w  %a5,%d7                     // the row above
    move.w  %d7,%d3
    lsr.w   #1,%d3
    or.w    %d7,%d3
    move.w  %d2,%d0
    lsr.w   #1,%d0
    or.w    %d0,%d3
    move.w  %d2,%d0
    not.w   %d0
    and.w   %d0,%d3                     // not on the ink
    and.w   ARG_SHADOWS(%sp),%d3
    movea.w %d2,%a5
    move.w  %d2,%d0
    or.w    %d3,%d0
    jeq     .Lempty\@
    move.w  ARG_SHIFT(%sp),%d1
    swap    %d2                         // the left pixel to its place in the first tile, bit 31 its left
    clr.w   %d2
    lsr.l   %d1,%d2
    swap    %d3
    clr.w   %d3
    lsr.l   %d1,%d3
    tile    0
    tile    32
    tile    64
.Lempty\@:
.endm

func portGlyphRows
    movem.l %d2-%d7/%a2-%a5,-(%sp)
    move.l  ARGS(%sp),%a0
    move.l  ARGS+4(%sp),%a1
    move.l  ARGS+16(%sp),%d6
    move.l  ARGS+20(%sp),%a3
    lea     tfbSpreadPixels,%a2
    lea     28(%a0),%a4
    suba.l  %a5,%a5
1:  move.w  (%a0)+,%d2
    row
    adda.w  (%a3)+,%a1
    cmpa.l  %a4,%a0
    jne     1b
    moveq   #0,%d2                      // the shadow under the last row
    row
    movem.l (%sp)+,%d2-%d7/%a2-%a5
    rts

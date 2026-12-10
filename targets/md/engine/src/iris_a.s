// Picture effects $0C/$0D, the round iris (main.c PORT_IRIS, scripts/iris_tables.py): plane B's frame
// from the table and the picture on the screen, a run of rows at a time.
//
// void portIrisRows(IrisMake *make)
//
// A frame of port_iris_lines: u8 the first row the circle crosses, u8 the rows n, the n rows' ranges (a,
// f, g, b), then each edge cell's 8 lines as 4 pairs, a byte each: the pair's index in make->masks
// (u32[2], the two lines' masks). Cells [0, a) and [b, 32) of a row
// are outside (tile 0), [f, g) inside (the picture's entry + 16; a picture with a tile per cell: the
// cell's tile), the rest edges; a row outside the n is outside. An edge cell gets the next slot's tile
// with the picture's flags, and the slot the picture's pixels (from its page, or read back from VRAM for
// a cell with people burned in), each tile row ANDed with its line's mask; no cell is flipped
// (iris_tables.check_unflipped). iris_tables.make is the same in Python.
//
// It makes the rows from make->row up to make->end and keeps its place in make (the next row's ranges,
// the next edge cell's masks, the edge tiles made), so that main.c can make a frame in two halves, one a
// frame: the widest circles' take more than a frame. The time is the edge cells' (up to about 100, 8
// tile rows each) and the map's 896 entries, which go two a long. The converter has worked out which
// cells are what and every mask, so nothing here compares.
//
// Registers: d1 a pair of masks' offset, d3 the picture's tiles (in edge runs), d5 the
// run's cells, d6 the edge tiles made, d7 the cell; a0 the map out, a1 the tiles out, a2 the picture's
// map word of the cell, a3 the picture's pixels, a4 the frame below, a5 the masks, a6 the next mask
// offset.

#include "asm_mac.i"

// The frame on the stack; the slots' VRAM tiles follow it.
#define RANGES      0           // the next row's ranges
#define OWN         4
#define TILES       6
#define BURNED      10
#define CY          14
#define ROW0        16
#define ROWS        18
#define RA          20          // the row's ranges a, f, g, b
#define RF          22
#define RG          24
#define RB          26
#define SIZE        28          // the frame's bytes with the slots
#define MAKE        30
#define ENDA        34          // the end of the first slots' tiles
#define AFTER       38          // the tiles of the slots after them
#define END         42          // the row to stop at
#define SLOTS       44

// IrisMake (main.c checks the offsets).
#define M_MAP       0
#define M_TILES     4
#define M_BURNED    8
#define M_SLOTTILE  12
#define M_OUT       16
#define M_SLOTS     20
#define M_OWN       24
#define M_POOL      26
#define M_MASKS     28
#define M_AFTER     32
#define M_SPLIT     36
#define M_END       38
#define M_RANGES    40
#define M_STREAM    44
#define M_EDGES     48
#define M_ROW       50
#define M_ROW0      52
#define M_ROWS      54

#define VDP_DATA    0xC00000
#define VDP_CTRL    0xC00004
#define USER_INDEX  16          // TILE_USER_INDEX (main.c checks it)

func portIrisRows
    movem.l %d2-%d7/%a2-%a6,-(%sp)  // 11 registers: the argument is at 48(sp)
    move.l  48(%sp),%a3
    move.w  M_POOL(%a3),%d1
    move.w  %d1,%d0
    add.w   %d0,%d0
    addi.w  #SLOTS,%d0
    suba.w  %d0,%sp
    movea.l %sp,%a4
    move.w  %d0,SIZE(%a4)
    move.l  %a3,MAKE(%a4)
    movea.l M_SLOTTILE(%a3),%a1
    lea     SLOTS(%a4),%a2
    subq.w  #1,%d1
    bmi.s   2f
1:  move.w  (%a1)+,(%a2)+
    dbra    %d1,1b
2:  move.l  M_TILES(%a3),TILES(%a4)
    move.l  M_BURNED(%a3),BURNED(%a4)
    move.w  M_OWN(%a3),OWN(%a4)
    movea.l M_MASKS(%a3),%a5
    move.l  M_RANGES(%a3),RANGES(%a4)
    movea.l M_STREAM(%a3),%a6
    move.w  M_EDGES(%a3),%d6
    move.w  M_ROW0(%a3),ROW0(%a4)
    move.w  M_ROWS(%a3),ROWS(%a4)
    move.w  M_END(%a3),END(%a4)
    move.l  M_AFTER(%a3),AFTER(%a4)
    move.w  M_ROW(%a3),%d0
    move.w  %d0,CY(%a4)
    move.w  %d0,%d7
    lsl.w   #5,%d7                  // the row's first cell
    moveq   #0,%d1
    move.w  %d7,%d1
    add.l   %d1,%d1
    movea.l M_MAP(%a3),%a2
    adda.l  %d1,%a2
    movea.l M_OUT(%a3),%a0
    adda.l  %d1,%a0
    moveq   #0,%d1                  // the first slots end at the split
    move.w  M_SPLIT(%a3),%d1
    lsl.l   #5,%d1
    movea.l M_SLOTS(%a3),%a1
    adda.l  %d1,%a1
    move.l  %a1,ENDA(%a4)
    moveq   #0,%d1                  // the next slot's tile
    move.w  %d6,%d1
    sub.w   M_SPLIT(%a3),%d1
    bcc.s   3f
    move.w  %d6,%d1
    lsl.l   #5,%d1
    movea.l M_SLOTS(%a3),%a1
    adda.l  %d1,%a1
    bra.s   4f
3:  lsl.l   #5,%d1
    movea.l M_AFTER(%a3),%a1
    adda.l  %d1,%a1
4:  moveq   #0,%d1
row:
    move.w  CY(%a4),%d0
    cmp.w   END(%a4),%d0
    bhs     done
    sub.w   ROW0(%a4),%d0
    cmp.w   ROWS(%a4),%d0
    bhs     outside                 // unsigned: above the rows is past them
    movea.l RANGES(%a4),%a3
    moveq   #0,%d0
    move.b  (%a3)+,%d0
    move.w  %d0,RA(%a4)
    move.b  (%a3)+,%d0
    move.w  %d0,RF(%a4)
    move.b  (%a3)+,%d0
    move.w  %d0,RG(%a4)
    move.b  (%a3)+,%d0
    move.w  %d0,RB(%a4)
    move.l  %a3,RANGES(%a4)
    move.w  RA(%a4),%d5             // [0, a): outside
    bsr     out_run
    move.w  RF(%a4),%d5             // [a, f): edges
    sub.w   RA(%a4),%d5
    bsr     edge_run
    move.w  RG(%a4),%d5             // [f, g): inside
    sub.w   RF(%a4),%d5
    bsr     full_run
    move.w  RB(%a4),%d5             // [g, b): edges
    sub.w   RG(%a4),%d5
    bsr     edge_run
    moveq   #32,%d5                 // [b, 32): outside
    sub.w   RB(%a4),%d5
    bsr     out_run
    bra.s   next
outside:
    moveq   #32,%d5
    bsr     out_run
next:
    addq.w  #1,CY(%a4)
    bra     row
done:
    movea.l MAKE(%a4),%a3           // the place, for the next call
    move.l  RANGES(%a4),M_RANGES(%a3)
    move.l  %a6,M_STREAM(%a3)
    move.w  %d6,M_EDGES(%a3)
    move.w  CY(%a4),M_ROW(%a3)
    adda.w  SIZE(%a4),%sp
    movem.l (%sp)+,%d2-%d7/%a2-%a6
    rts

// d5 cells outside: the blank tile.
out_run:
    add.w   %d5,%d7
    move.w  %d5,%d0
    add.w   %d0,%d0
    adda.w  %d0,%a2
    lsr.w   #1,%d5
    bcc.s   1f
    clr.w   (%a0)+
1:  subq.w  #1,%d5
    bmi.s   9f
2:  clr.l   (%a0)+
    dbra    %d5,2b
9:  rts

// d5 cells inside: the picture's entries + 16 (two a long; an entry's tile + 16 stays in its 11 bits),
// or their flags and each cell's own tile.
full_run:
    add.w   %d5,%d7
    tst.w   OWN(%a4)
    bne.s   5f
    move.l  #0x00100010,%d4
    lsr.w   #1,%d5
    bcc.s   1f
    move.w  (%a2)+,%d0
    add.w   %d4,%d0
    move.w  %d0,(%a0)+
1:  subq.w  #1,%d5
    bmi.s   9f
2:  move.l  (%a2)+,%d0
    add.l   %d4,%d0
    move.l  %d0,(%a0)+
    dbra    %d5,2b
9:  rts
5:  move.w  %d7,%d2                 // the first cell's own tile
    sub.w   %d5,%d2
    addi.w  #USER_INDEX,%d2
    lsr.w   #1,%d5
    bcc.s   6f
    move.w  (%a2)+,%d0
    andi.w  #0xF800,%d0
    or.w    %d2,%d0
    move.w  %d0,(%a0)+
    addq.w  #1,%d2
6:  subq.w  #1,%d5
    bmi.s   9b
    move.w  %d2,%d0                 // two cells' tiles a long
    swap    %d2
    move.w  %d0,%d2
    addq.w  #1,%d2
    move.l  #0xF800F800,%d3
    move.l  #0x00020002,%d4
7:  move.l  (%a2)+,%d0
    and.l   %d3,%d0
    or.l    %d2,%d0
    move.l  %d0,(%a0)+
    add.l   %d4,%d2
    dbra    %d5,7b
    rts

// d5 edge cells: each the next slot, its pixels masked line by line (d3 the picture's tiles).
.macro edge_cell burned
1:  cmpa.l  ENDA(%a4),%a1           // past the first slots: the others' buffer
    bne.s   0f
    movea.l AFTER(%a4),%a1
0:  move.w  (%a2)+,%d0
    move.w  %d6,%d2
    add.w   %d2,%d2
    move.w  SLOTS(%a4,%d2.w),%d2
    move.w  %d0,%d4
    andi.w  #0xF800,%d4
    or.w    %d2,%d4
    move.w  %d4,(%a0)+
    addq.w  #1,%d6
    .if \burned
    bsr     burned_cell
    beq.s   3f
    .endif
2:  movea.l %d3,%a3                 // the picture's tile
    moveq   #0,%d2
    move.w  %d0,%d2
    andi.w  #0x07FF,%d2
    lsl.l   #5,%d2
    adda.l  %d2,%a3
3:  .rept 4
    moveq   #0,%d1
    move.b  (%a6)+,%d1
    lsl.w   #3,%d1                  // the pair's offset in the masks
    move.l  (%a3)+,%d0
    and.l   0(%a5,%d1.w),%d0
    move.l  %d0,(%a1)+
    move.l  (%a3)+,%d0
    and.l   4(%a5,%d1.w),%d0
    move.l  %d0,(%a1)+
    .endr
    addq.w  #1,%d7
    dbra    %d5,1b
    rts
.endm

edge_run:
    subq.w  #1,%d5
    bmi     9f
    move.l  TILES(%a4),%d3
    tst.l   BURNED(%a4)
    bne     edge_burned
    edge_cell 0
9:  rts
edge_burned:
    edge_cell 1

// Z set: people are burned in the cell, and a3 holds its own tile (16 + the cell) read back from VRAM
// into the tile out. Keeps d0, d3.
burned_cell:
    movea.l BURNED(%a4),%a3
    move.w  %d7,%d2
    lsr.w   #3,%d2
    move.b  0(%a3,%d2.w),%d2
    moveq   #7,%d4
    and.w   %d7,%d4
    btst    %d4,%d2
    beq.s   9f                      // Z clear: not burned (btst sets Z when the bit is clear)
    move.w  %d7,%d2
    addi.w  #USER_INDEX,%d2
    lsl.w   #5,%d2                  // the tile's VRAM address
    moveq   #0,%d4
    move.w  %d2,%d4
    andi.w  #0x3FFF,%d4
    swap    %d4
    rol.w   #2,%d2
    andi.w  #3,%d2
    move.w  %d2,%d4                 // a VRAM read from the address
    move.w  %sr,-(%sp)              // no interrupt between the address and the reads
    ori.w   #0x0700,%sr
    move.l  %d4,VDP_CTRL
    .irp k,0,4,8,12,16,20,24,28
    move.l  VDP_DATA,\k(%a1)
    .endr
    move.w  (%sp)+,%sr
    movea.l %a1,%a3
    moveq   #0,%d2                  // Z set
    rts
9:  moveq   #1,%d2                  // Z clear
    rts

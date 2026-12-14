; The text's inner loops for text.c (SDCC's C makes variable shifts and 2-D
; array indexing slow). Arguments come in globals; IX and IY are kept.
	.module draw
	.globl	_snow_first
	.globl	_snow_end
	.globl	_snow_bank
	.globl	_snow_at
	.globl	_snow_wind
	.globl	_wind_first
	.globl	_wind_end
	.globl	_wind_bank
	.globl	_wind_at
	.globl	_wind_count
	.globl	_wind_near_x
	.globl	_wind_near_y
	.globl	_wind_far_x
	.globl	_wind_far_y
SNOW_RECORD = 192		; gg_snow's RECORD and, high byte, the end of a bank's records
SNOW_RECORDS_END = 0xBF
FOREST_RECORD = 128		; gg_snow's FOREST_RECORD and, high byte, the end of a bank's records
FOREST_RECORDS_END = 0xC0
FOREST_Y0 = 0x8000 + 258	; gg_snow's Y0_AT in the forest's first bank
FOREST_LAYER = 32		; gg_snow's LAYER
FOREST_WIDTH = 168		; gg_snow's WIDTH and HEIGHT: the rings
FOREST_HEIGHT = 160
FOREST_X = 40			; gg_snow's WINDOW_X - 8: VDP X of the ring's 0
FOREST_Y = 7			; gg_snow's WINDOW_Y - SPRITE_HEIGHT - 1: the table's Y of the ring's 0
FOREST_LATE = 0xD0		; from this line on the forest's tables are not written (they take about 42 of the 70)
	.area	_DATA
_draw_src::	.ds	2		; glyph rows: 14 big-endian 16-bit rows
_draw_dst::	.ds	2		; ink bitmap byte of the first row (20 bytes a line)
_draw_shift::	.ds	1		; pixel offset in that byte (0-7)
_draw_bytes::	.ds	1		; bytes left in the line (1-3 written)
_cp_ink::	.ds	2		; ink bitmap byte of the cell's first row
_cp_bg::	.ds	2		; the picture's tile of the cell (32 bytes)
_cp_out::	.ds	2		; the composed tile (32 bytes)
_cp_flags::	.ds	1		; bit 0: a cell to the left, bit 1: a row above the cell
_cp_select::	.ds	1		; rows (bit 7: the first) whose ink is color 13, not 15
_write_names::	.ds	1		; 0: write_cell leaves the name table entry (it is right)
draw_count:	.ds	1
rf_select:	.ds	1		; refresh_cell: the selected rows (bit 7: the first)

	.area	_CODE

; void draw_rows(void): OR the glyph's 14 rows, shifted right by draw_shift, into
; the ink bitmap.
_draw_rows::
	push	ix
	ld	ix, (_draw_dst)
	ld	de, (_draw_src)
	ld	a, #14
	ld	(draw_count), a
1$:	ld	a, (de)
	ld	h, a
	inc	de
	ld	a, (de)
	ld	l, a
	inc	de
	or	h
	jr	z, 4$			; an empty row
	ld	c, #0
	ld	a, (_draw_shift)
	or	a
	jr	z, 3$
	ld	b, a
2$:	srl	h
	rr	l
	rr	c
	djnz	2$
3$:	ld	a, 0 (ix)
	or	h
	ld	0 (ix), a
	ld	a, (_draw_bytes)
	cp	#2
	jr	c, 4$
	ld	a, 1 (ix)
	or	l
	ld	1 (ix), a
	ld	a, (_draw_bytes)
	cp	#3
	jr	c, 4$
	ld	a, 2 (ix)
	or	c
	ld	2 (ix), a
4$:	ld	bc, #20
	add	ix, bc
	ld	hl, #draw_count
	dec	(hl)
	jr	nz, 1$
	pop	ix
	ret

; void compose_cell(void): the cell's tile, the picture's with the text (color
; 15, or 13 in the rows of cp_select) and its shadow (color 14: 1 pixel right,
; down and down-right of the ink) over it.
_compose_cell::
	push	ix
	push	iy
	ld	ix, (_cp_ink)
	ld	iy, (_cp_out)
	ld	hl, (_cp_bg)
	ld	a, (_cp_flags)
	ld	c, a
	ld	b, #8
	ld	a, (_cp_select)
	or	a
	jp	nz, compose_select
1$:	ld	d, 0 (ix)		; d: the ink
	xor	a
	bit	1, c
	jr	z, 2$
	ld	a, -20 (ix)		; the row above
	ld	e, a
	srl	a
	or	e
	bit	0, c
	jr	z, 2$
	ld	e, a
	ld	a, -21 (ix)		; above, to the left: its last pixel
	rrca
	and	#0x80
	or	e
2$:	ld	e, a
	ld	a, d
	srl	a
	or	e
	ld	e, a
	bit	0, c
	jr	z, 3$
	ld	a, -1 (ix)		; to the left: its last pixel
	rrca
	and	#0x80
	or	e
	ld	e, a
3$:	ld	a, d
	or	e
	ld	e, a			; e: ink or shadow
	cpl
	and	(hl)
	or	d
	ld	0 (iy), a		; plane 0: the picture's, 1 under the ink, 0 under the shadow
	inc	hl
	ld	a, (hl)
	or	e
	ld	1 (iy), a
	inc	hl
	ld	a, (hl)
	or	e
	ld	2 (iy), a
	inc	hl
	ld	a, (hl)
	or	e
	ld	3 (iy), a
	inc	hl
	ld	de, #4
	add	iy, de
	ld	de, #20
	add	ix, de
	set	1, c
	djnz	1$
	pop	iy
	pop	ix
	ret

; compose_cell for a cell with rows of cp_select: plane 1 of their ink is 0
; (13 = %1101). cp_select is rotated through all 8 rows, so it ends unchanged.
compose_select:
1$:	ld	d, 0 (ix)		; d: the ink
	xor	a
	bit	1, c
	jr	z, 2$
	ld	a, -20 (ix)		; the row above
	ld	e, a
	srl	a
	or	e
	bit	0, c
	jr	z, 2$
	ld	e, a
	ld	a, -21 (ix)		; above, to the left: its last pixel
	rrca
	and	#0x80
	or	e
2$:	ld	e, a
	ld	a, d
	srl	a
	or	e
	ld	e, a
	bit	0, c
	jr	z, 3$
	ld	a, -1 (ix)		; to the left: its last pixel
	rrca
	and	#0x80
	or	e
	ld	e, a
3$:	ld	a, d
	or	e
	ld	e, a			; e: ink or shadow
	cpl
	and	(hl)
	or	d
	ld	0 (iy), a		; plane 0
	inc	hl
	ld	a, (_cp_select)
	rlca
	ld	(_cp_select), a
	ld	a, (hl)		; (the carry: this row is selected)
	jr	nc, 4$
	or	e
	xor	d			; a selected row: no plane 1 under the ink
	jr	5$
4$:	or	e
5$:	ld	1 (iy), a
	inc	hl
	ld	a, (hl)
	or	e
	ld	2 (iy), a
	inc	hl
	ld	a, (hl)
	or	e
	ld	3 (iy), a
	inc	hl
	ld	de, #4
	add	iy, de
	ld	de, #20
	add	ix, de
	set	1, c
	djnz	1$
	pop	iy
	pop	ix
	ret

; void write_cell(unsigned int cell, const unsigned char *tile): HL = cell, DE =
; its tile (32 bytes). Writes the tile to the cell's VRAM tile (1 + cell) and the
; cell's name table entry with the picture's palette, interrupts off, at the pace
; upload_tile keeps (so during the display too).
_write_cell::
	di
	push	hl
	inc	hl			; tile 1 + cell at (1 + cell) * 32
	add	hl, hl
	add	hl, hl
	add	hl, hl
	add	hl, hl
	add	hl, hl
	ld	a, l
	out	(0xBF), a
	ld	a, h
	or	#0x40
	out	(0xBF), a
	ex	de, hl
	ld	c, #0xBE
	ld	b, #32
1$:	outi
	jp	nz, 1$
	pop	hl
	ld	a, (_write_names)
	or	a
	jp	nz, name_of
	ei				; the name table entry is already right
	ret

; void refresh_cell(unsigned int cell): HL = an inked cell. Composes it as
; compose_cell does (the picture's tile from the pool, the ink in 15, or 13 in the
; rows from select_top to select_bottom right of column 0, the shadow in 14) and
; writes each row to the cell's VRAM tile as it is made, then the name table
; entry as write_cell does. About 3,000 cycles, where compose() and write_cell()
; from C take about 8,400. Interrupts are off for the cell; the planes are written
; at least 28 cycles apart (the VDP's pace during the display).
_refresh_cell::
	push	ix
	push	hl			; the cell
	ld	de, #_row_of
	add	hl, de
	ld	b, (hl)			; b: its row r
	pop	hl
	push	hl
	ld	a, b
	add	a, a
	add	a, a
	ld	c, a
	add	a, a
	add	a, a
	add	a, c			; 20 r, its low byte
	ld	c, a
	ld	a, l
	sub	c
	ld	c, a			; c: its column
	push	bc
	ld	l, b			; ix: the ink of its first row, ink + 160 r + column
	ld	h, #0
	add	hl, hl
	add	hl, hl
	add	hl, hl
	add	hl, hl
	add	hl, hl
	ld	d, h
	ld	e, l
	add	hl, hl
	add	hl, hl
	add	hl, de
	ld	e, c
	ld	d, #0
	add	hl, de
	ld	de, #_ink
	add	hl, de
	push	hl
	pop	ix
	xor	a			; rf_select: rows 8 r.. inside select_top..select_bottom - 1
	ld	(rf_select), a
	ld	a, (_select_bottom)
	or	a
	jr	z, 6$
	ld	a, c
	or	a
	jr	z, 6$
	ld	a, (_select_top)
	ld	d, a
	ld	a, (_select_bottom)
	ld	c, a
	ld	a, b
	add	a, a
	add	a, a
	add	a, a			; a: the row's display line
	ld	b, #8
	ld	e, #0
5$:	sla	e
	cp	d
	jr	c, 4$
	cp	c
	jr	nc, 4$
	inc	e
4$:	inc	a
	djnz	5$
	ld	a, e
	ld	(rf_select), a
6$:	pop	bc
	ld	a, c			; c: bit 0 a cell to the left, bit 1 a row above
	or	a
	ld	c, #0
	jr	z, 7$
	inc	c
7$:	ld	a, b
	or	a
	jr	z, 8$
	set	1, c
8$:	pop	hl			; hl: the picture's tile through slot 1 (write_picture_cell)
	push	hl
	add	hl, hl
	ld	de, #_pic_cells
	add	hl, de
	ld	e, (hl)
	inc	hl
	ld	d, (hl)
	ld	a, d
	and	#0x7F
	srl	a
	ld	b, a
	ld	a, (_tiles_bank)
	add	a, b
	ld	(0xFFFE), a
	ld	a, d
	and	#0x01
	ld	h, a
	ld	l, e
	add	hl, hl
	add	hl, hl
	add	hl, hl
	add	hl, hl
	add	hl, hl
	ld	a, h
	or	#0x40
	ld	h, a
	ex	(sp), hl		; hl: the cell, the tile on the stack
	push	hl
	inc	hl			; its VRAM tile 1 + cell
	add	hl, hl
	add	hl, hl
	add	hl, hl
	add	hl, hl
	add	hl, hl
	di
	ld	a, l
	out	(0xBF), a
	ld	a, h
	or	#0x40
	out	(0xBF), a
	pop	de
	pop	hl
	push	de			; the cell, for the name table
	ld	b, #8
1$:	ld	d, 0 (ix)		; d: the ink (compose_cell's rows)
	xor	a
	bit	1, c
	jr	z, 2$
	ld	a, -20 (ix)
	ld	e, a
	srl	a
	or	e
	bit	0, c
	jr	z, 2$
	ld	e, a
	ld	a, -21 (ix)
	rrca
	and	#0x80
	or	e
2$:	ld	e, a
	ld	a, d
	srl	a
	or	e
	ld	e, a
	bit	0, c
	jr	z, 3$
	ld	a, -1 (ix)
	rrca
	and	#0x80
	or	e
	ld	e, a
3$:	ld	a, d
	or	e
	ld	e, a			; e: ink or shadow
	cpl
	and	(hl)
	or	d
	out	(0xBE), a		; plane 0
	inc	hl
	ld	a, (rf_select)
	rlca
	ld	(rf_select), a
	ld	a, (hl)
	jr	nc, 9$
	or	e
	xor	d			; a selected row: no plane 1 under the ink
	jr	10$
9$:	or	e
10$:	out	(0xBE), a		; plane 1
	inc	hl
	ld	a, (hl)
	or	e
	out	(0xBE), a		; plane 2
	inc	hl
	ld	a, (hl)
	or	e
	out	(0xBE), a		; plane 3
	inc	hl
	ld	de, #20
	add	ix, de
	set	1, c
	djnz	1$
	pop	hl			; the cell
	pop	ix
	ld	a, (_write_names)
	or	a
	jp	nz, name_of
	ei
	ret

; void write_picture_cell(unsigned int cell): HL = cell. As write_cell, with the
; picture's own tile of the cell (from the tile pool through slot 1).
_write_picture_cell::
	push	hl
	add	hl, hl
	ld	de, #_pic_cells
	add	hl, de
	ld	e, (hl)
	inc	hl
	ld	d, (hl)			; de: tile index | palette << 15
	ld	a, d
	and	#0x7F
	srl	a			; index >> 9
	ld	b, a
	ld	a, (_tiles_bank)
	add	a, b
	ld	(0xFFFE), a
	ld	a, d
	and	#0x01
	ld	h, a
	ld	l, e
	add	hl, hl
	add	hl, hl
	add	hl, hl
	add	hl, hl
	add	hl, hl
	ld	a, h
	or	#0x40
	ld	h, a			; hl: 0x4000 + (index & 511) * 32
	ex	de, hl
	pop	hl
	jp	_write_cell

; The name table entry of cell HL: its tile 1 + cell, the picture's palette bit.
; The VDP holds one written byte until its next free access slot (during the
; display every 26 cycles or so, as upload_tile paces), so the two data bytes
; are written well apart and the address is set long after the tile's last byte.
name_of:
	push	hl
	add	hl, hl
	push	hl
	ld	de, #_pic_cells + 1
	add	hl, de
	ld	a, (hl)			; palette << 7
	rlca
	rlca
	rlca
	rlca
	and	#0x08
	ld	b, a
	pop	hl
	ld	de, #_nt_address
	add	hl, de
	ld	e, (hl)
	inc	hl
	ld	d, (hl)			; de: the entry's address
	pop	hl
	inc	hl			; tile 1 + cell
	ld	a, e
	out	(0xBF), a
	ld	a, d
	or	#0x40
	out	(0xBF), a
	ld	a, l
	out	(0xBE), a
	ex	(sp), hl		; 38 cycles for the VDP to take the first byte
	ex	(sp), hl
	ld	a, h
	or	b
	out	(0xBE), a
	ei
	ret

; void name_shared(unsigned int cell): HL = cell. The cell's name table entry pointing at the tile
; the picture's shared cells all show (_shared_tile, text.c), with the picture's palette bit: a cell
; whose tile is that one is drawn by this alone, with no pattern written (2026-12-13, the user: the
; red ending filled the screen a pattern at a time though every cell held the same tile).
_name_shared::
	di
	add	hl, hl
	push	hl
	ld	de, #_pic_cells + 1
	add	hl, de
	ld	a, (hl)			; palette << 7
	rlca
	rlca
	rlca
	rlca
	and	#0x08
	ld	b, a
	pop	hl
	ld	de, #_nt_address
	add	hl, de
	ld	e, (hl)
	inc	hl
	ld	d, (hl)			; de: the entry's address
	ld	hl, (_shared_tile)
	ld	a, e
	out	(0xBF), a
	ld	a, d
	or	#0x40
	out	(0xBF), a
	ld	a, l
	out	(0xBE), a
	ex	(sp), hl		; 38 cycles for the VDP to take the first byte
	ex	(sp), hl
	ld	a, h
	or	b
	out	(0xBE), a
	ei
	ret

; void clear_stale(void): writes every stale cell from the picture, back to back,
; and leaves none stale. For a page clear (none of them inked, write_names 0: only
; the tiles): about 1,100 cycles a cell, so a page's cells change within a few
; frames instead of the frame's other work spreading them over a dozen.
_clear_stale::
	push	ix
	ld	ix, #_stale
	ld	hl, #0			; the cell of the byte's bit 0
	ld	b, #45			; 360 cells
1$:	ld	a, 0 (ix)
	or	a
	jr	z, 4$
	ld	0 (ix), #0
	push	bc
	push	hl
	ld	c, a
	ld	b, #8
2$:	srl	c
	jr	nc, 3$
	push	bc
	push	hl
	call	_write_picture_cell
	pop	hl
	pop	bc
3$:	inc	hl
	djnz	2$
	pop	hl
	pop	bc
4$:	ld	de, #8
	add	hl, de
	inc	ix
	djnz	1$
	ld	hl, #0
	ld	(_text_stale), hl
	pop	ix
	ret

; void unpack_cells(const unsigned int *runs): HL = gg_scene.cell_runs. Only at picture load;
; figures and the opening effects need random access and keep uncompressed maps.
_unpack_cells::
	ld	de, #_pic_cells
1$:	ld	a, (hl)
	or	a
	ret	z
	jp	m, 2$
	inc	hl
	add	a, a			; 1..127 literal words
	ld	c, a
	ld	b, #0
	ldir
	jr	1$
2$:	and	#0x3f
	add	a, #2
	ld	b, a
	bit	6, (hl)			; Z: repeat, NZ: count up (kept through each word)
	inc	hl
	ld	c, (hl)
	inc	hl
	ld	a, (hl)
	inc	hl
	push	hl
	ld	h, a
	ld	l, c
3$:	ld	a, l
	ld	(de), a
	inc	de
	ld	a, h
	ld	(de), a
	inc	de
	jr	z, 4$
	inc	hl
4$:	djnz	3$
	pop	hl
	jr	1$

; void mark_changes(const unsigned int *cells): HL = another state's 360 cells.
; Copies the cells that differ into _pic_cells and marks them stale (counting
; _text_stale for each newly stale cell).
_mark_changes::
	push	ix
	ld	ix, #_stale
	ld	de, #_pic_cells
	ld	c, #1			; the cell's bit in its stale byte
	ld	a, #<360
	ld	(mark_count), a
	ld	a, #>360
	ld	(mark_count + 1), a
1$:	ld	a, (de)
	cp	(hl)
	jr	nz, 4$
	inc	hl
	inc	de
	ld	a, (de)
	cp	(hl)
	jr	nz, 3$
	inc	hl
	inc	de
2$:	rlc	c
	jr	nc, 6$
	inc	ix
6$:	push	hl
	ld	hl, (mark_count)
	dec	hl
	ld	(mark_count), hl
	ld	a, h
	or	l
	pop	hl
	jr	nz, 1$
	pop	ix
	ret
3$:	dec	hl
	dec	de
4$:	ld	a, (hl)
	ld	(de), a
	inc	hl
	inc	de
	ld	a, (hl)
	ld	(de), a
	inc	hl
	inc	de
	ld	a, 0 (ix)
	and	c
	jr	nz, 2$
	ld	a, 0 (ix)
	or	c
	ld	0 (ix), a
	push	hl
	ld	hl, (_text_stale)
	inc	hl
	ld	(_text_stale), hl
	pop	hl
	jr	2$

; void snow_vblank(void): from the frame interrupt, so that the snow moves in
; every frame, also while the main loop takes several to draw text. While it
; snows (text.c snow_first) the record of gg_snow's tables for this frame goes
; into the sprite table: the 64 sprites' Y to $3F00, their 64 pairs of X and
; pattern to $3F80, 26 cycles a byte (about 5,500 cycles in all). An interrupt
; that waited until the display is drawn leaves the table for a frame (the
; place in the tables moves on all the same). Everything else writes the VDP
; with interrupts off (the interrupt itself writes register 8). Uses AF, BC,
; DE, HL.
_snow_vblank::
	ld	a, (_snow_wind)
	or	a
	jp	nz, snow_forest
	ld	a, (_snow_first)
	or	a
	ret	z
	ld	hl, (_snow_at)
	ld	de, #SNOW_RECORD
	add	hl, de
	ld	a, h
	cp	#SNOW_RECORDS_END
	jr	c, 2$
	ld	hl, #0x8000		; the next bank, around to the first
	ld	a, (_snow_bank)
	inc	a
	ld	b, a
	ld	a, (_snow_end)
	cp	b
	ld	a, b
	jr	nz, 1$
	ld	a, (_snow_first)
1$:	ld	(_snow_bank), a
2$:	ld	(_snow_at), hl
	in	a, (0x7E)		; the line
	cp	#0xC0
	ret	c			; not the VBlank any more
	ld	a, (0xFFFF)
	push	af
	ld	a, (_snow_bank)
	ld	(0xFFFF), a
	xor	a
	out	(0xBF), a
	ld	a, #0x7F
	out	(0xBF), a
	ld	c, #0xBE
	ld	b, #64
3$:	outi
	jp	nz, 3$
	ld	a, #0x80
	out	(0xBF), a
	ld	a, #0x7F
	out	(0xBF), a
	ld	b, #128
4$:	outi
	jp	nz, 4$
	pop	af
	ld	(0xFFFF), a
	ret

; The forest (text.c snow_wind): the source's wind counter ($1CEC, snow_wind.py) goes on by 2, and its
; table's word ($1CEC >> 5) & $FE in the forest's first bank gives the steps of the far layer (the wind
; before, $1CEA) and the next word those of the near (the wind now, $1CE8), on the rings. Early in the
; VBlank the sprites' Y go to $3F00 (y0 and the layer's offset on the ring) and their X with the pattern
; to $3F80 (the frame's record of their wander and the layer's offset), about 9,000 cycles; later only the
; places move on.
snow_forest:
	ld	hl, (_wind_count)
	inc	hl
	inc	hl
	ld	(_wind_count), hl
	ld	a, l
	and	#0xE0
	rlca
	rlca
	rlca
	ld	b, a
	ld	a, h
	add	a, a
	add	a, a
	add	a, a
	or	b
	and	#0xFE
	ld	l, a
	ld	h, #0x80
	ld	a, (0xFFFF)
	push	af
	ld	a, (_snow_wind)
	ld	(0xFFFF), a
	ld	c, #FOREST_WIDTH
	ld	a, (_wind_far_x)
	call	ring_add
	ld	(_wind_far_x), a
	ld	c, #FOREST_HEIGHT
	ld	a, (_wind_far_y)
	call	ring_add
	ld	(_wind_far_y), a
	ld	c, #FOREST_WIDTH
	ld	a, (_wind_near_x)
	call	ring_add
	ld	(_wind_near_x), a
	ld	c, #FOREST_HEIGHT
	ld	a, (_wind_near_y)
	call	ring_add
	ld	(_wind_near_y), a
	in	a, (0x7E)		; the line
	cp	#0xC0
	jr	c, 5$			; not the VBlank any more
	cp	#FOREST_LATE
	jr	nc, 5$			; too late in it
	xor	a
	out	(0xBF), a
	ld	a, #0x7F
	out	(0xBF), a
	ld	c, #0xBE
	ld	hl, #FOREST_Y0
	ld	a, (_wind_near_y)
	call	forest_y
	ld	a, (_wind_far_y)
	call	forest_y
	ld	a, (_wind_bank)
	ld	(0xFFFF), a
	ld	a, #0x80
	out	(0xBF), a
	ld	a, #0x7F
	out	(0xBF), a
	ld	hl, (_wind_at)
	ld	a, (_wind_near_x)
	call	forest_x
	ld	a, (_wind_far_x)
	call	forest_x
5$:	ld	hl, (_wind_at)		; the next frame's record
	ld	de, #FOREST_RECORD
	add	hl, de
	ld	a, h
	cp	#FOREST_RECORDS_END
	jr	c, 7$
	ld	hl, #0x8000
	ld	a, (_wind_bank)
	inc	a
	ld	b, a
	ld	a, (_wind_end)
	cp	b
	ld	a, b
	jr	nz, 6$
	ld	a, (_wind_first)
6$:	ld	(_wind_bank), a
7$:	ld	(_wind_at), hl
	pop	af
	ld	(0xFFFF), a
	ret

; A = (A + (HL)) mod C, for both below C; HL + 1.
ring_add:
	add	a, (hl)
	inc	hl
	jr	c, 1$
	cp	c
	ret	c
1$:	sub	c
	ret

; A layer's FOREST_LAYER Y from HL (y0 on the ring) moved by A on it, to the VDP (port C). HL past them.
forest_y:
	neg
	add	a, #FOREST_HEIGHT	; D: the y0 from which they wrap
	ld	d, a
	ld	b, #FOREST_LAYER
1$:	ld	a, (hl)
	inc	hl
	sub	d
	jr	c, 2$
	add	a, #FOREST_Y		; wrapped: y0 + offset - HEIGHT
	out	(c), a
	djnz	1$
	ret
2$:	add	a, #FOREST_Y + FOREST_HEIGHT
	out	(c), a
	djnz	1$
	ret

; A layer's FOREST_LAYER pairs of X (on the ring) moved by A and pattern from HL to the VDP (port C).
forest_x:
	neg
	add	a, #FOREST_WIDTH	; D: the X from which they wrap
	ld	d, a
	ld	b, #FOREST_LAYER
1$:	ld	a, (hl)
	inc	hl
	sub	d
	jr	c, 2$
	add	a, #FOREST_X
	jr	3$
2$:	add	a, #FOREST_X + FOREST_WIDTH
3$:	out	(c), a
	outi
	jr	nz, 1$
	ret

	.area	_DATA
mark_count:	.ds	2

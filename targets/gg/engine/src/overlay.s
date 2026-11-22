; Cell composition of the name check and the name entry for profile.c (bank 1,
; like profile.c). Arguments come in globals (draw.s's cp_* and the ones here);
; IX and IY are kept.
	.module overlay
	.globl	_cp_ink, _cp_bg, _cp_out, _cp_flags, _cp_select, _strips, _nt_address, _ink

	.area	_DATA
_ov_masks::	.ds	24		; per row: the painted pixels' plane 0 bits, plane 1 bits, all of them
_sc_text::	.ds	2		; strip_apply's arguments
_sc_shadow::	.ds	2
_sc_stride::	.ds	1
_sc_first::	.ds	1
_sc_rows::	.ds	1
_uc_cell::	.ds	2		; upload_cell's arguments
_uc_want::	.ds	2
_uc_pool_bank::	.ds	1
_uc_data_bank::	.ds	1
_ink_count::	.ds	1		; ink_tiles' cells
_ov_slot::	.ds	2		; ov_tile's VRAM tile
ck_tile:	.ds	32
uc_slot:	.ds	2
_sc_c::		.ds	1		; strips_cell's cell
_sc_cy::	.ds	1
strip_row:	.ds	1
ov_sel:		.ds	1

	.area	_BANK1

; void overlay_cell(void): cp_out = the tile at cp_bg (32 bytes, copied first)
; with, from below: the pixels painted by ov_masks (the strips or boxes: every
; slot they use has planes 2 and 3, so a row gives which of them have plane 0
; and plane 1), the ink's shadow (14: 1 pixel right, down and down-right of it)
; and the ink (15, or 13 in the rows of cp_select). cp_ink and cp_flags as
; draw.s compose_cell.
_overlay_cell::
	push	ix
	push	iy
	ld	hl, (_cp_bg)
	ld	de, (_cp_out)
	ld	bc, #32
	ldir
	ld	ix, (_cp_ink)
	ld	iy, #_ov_masks
	ld	a, (_cp_select)
	ld	(ov_sel), a
	ld	hl, (_cp_out)
	ld	a, (_cp_flags)
	ld	c, a
	ld	b, #8
1$:	ld	d, 0 (ix)		; d: the ink (the shadow as compose_cell)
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
	ld	e, a			; e: the ink or its shadow
	push	bc
	cpl
	ld	c, a			; c: neither
	ld	a, 1 (iy)
	and	c
	ld	b, a
	ld	a, d
	xor	e			; the shadow
	or	b
	ld	b, a			; b: plane 1 (the shadow, the painted pixels' outside the ink and shadow)
	ld	a, (ov_sel)
	rlca
	ld	(ov_sel), a
	jr	c, 4$			; a selected row: no plane 1 under the ink
	ld	a, d
	or	b
	ld	b, a
4$:	ld	a, 0 (iy)
	and	c
	or	d
	ld	c, a			; c: plane 0
	ld	a, 2 (iy)
	or	e
	ld	d, a			; d: every pixel over the picture
	cpl
	ld	e, a
	ld	a, (hl)
	and	e
	or	c
	ld	(hl), a
	inc	hl
	ld	a, (hl)
	and	e
	or	b
	ld	(hl), a
	inc	hl
	ld	a, (hl)
	or	d
	ld	(hl), a
	inc	hl
	ld	a, (hl)
	or	d
	ld	(hl), a
	inc	hl
	pop	bc
	ld	de, #3
	add	iy, de
	ld	de, #20
	add	ix, de
	set	1, c
	dec	b
	jp	nz, 1$
	pop	iy
	pop	ix
	ret

; void upload_ink_tile(const unsigned char *ink): HL = the cell's first ink byte
; (20 bytes a line). Writes its tile, the ink in slot 15 and the rest in slot 14
; (a row: the ink, then 0xFF three times), to the VDP data port at least 26
; cycles apart, as upload.s upload_tile.
_upload_ink_tile::
	ld	de, #20
	ld	b, #8
	ld	c, #0xFF
1$:	ld	a, (hl)
	out	(0xBE), a
	add	hl, de
	ld	a, c
	out	(0xBE), a
	nop
	nop
	nop
	ld	a, c
	out	(0xBE), a
	nop
	nop
	nop
	ld	a, c
	out	(0xBE), a
	djnz	1$
	ret

; void strip_apply(void): paints sc_rows rows of a strip into the tile at cp_out
; from its row sc_first: the text (sc_text, a byte a row, sc_stride bytes
; apart) in slot 15, its outline (sc_shadow bytes after the text) in slot 14.
_strip_apply::
	ld	a, (_sc_first)
	add	a, a
	add	a, a
	ld	e, a
	ld	d, #0
	ld	hl, (_cp_out)
	add	hl, de
	ld	de, (_sc_text)
	ld	a, (_sc_rows)
	ld	b, a
1$:	push	hl
	ld	hl, (_sc_shadow)
	add	hl, de
	ld	c, (hl)			; c: the outline
	pop	hl
	ld	a, (de)
	push	de
	ld	d, a			; d: the text
	or	c
	ld	e, a			; e: the text or its outline
	cpl
	and	(hl)
	or	d
	ld	(hl), a			; plane 0: set under the text, clear under the outline
	inc	hl
	ld	a, (hl)
	or	e
	ld	(hl), a
	inc	hl
	ld	a, (hl)
	or	e
	ld	(hl), a
	inc	hl
	ld	a, (hl)
	or	e
	ld	(hl), a
	inc	hl
	pop	de
	ld	a, (_sc_stride)
	add	a, e
	ld	e, a
	adc	a, d
	sub	e
	ld	d, a
	djnz	1$
	ret

; void strips_cell(void): paints into cp_out the strips of _strips (4 of 8
; bytes: first tile column, column past the last, first line, tiles across,
; the first text byte in slot 2, the outline's offset) that reach the cell in
; column sc_c from line sc_cy (strip_apply).
_strips_cell::
	push	ix
	ld	ix, #_strips
	ld	b, #4
1$:	push	bc
	ld	a, (_sc_c)
	cp	0 (ix)
	jp	c, 9$			; left of the strip
	cp	1 (ix)
	jp	nc, 9$			; right of it
	ld	a, (_sc_cy)
	add	a, #8
	cp	2 (ix)
	jp	c, 9$			; above it
	jp	z, 9$
	ld	a, 2 (ix)
	add	a, #16
	ld	c, a
	ld	a, (_sc_cy)
	cp	c
	jp	nc, 9$			; below it
	sub	2 (ix)			; the cell's first line in the strip
	jr	nc, 2$
	neg				; the strip starts in the cell
	ld	(_sc_first), a
	xor	a
	jr	3$
2$:	ld	c, a
	xor	a
	ld	(_sc_first), a
	ld	a, c
3$:	ld	(strip_row), a		; the strip's first line painted
	ld	c, a
	ld	a, #16
	sub	c
	ld	c, a			; its lines left
	ld	a, (_sc_first)
	ld	b, a
	ld	a, #8
	sub	b			; the cell's lines left
	cp	c
	jr	c, 4$
	ld	a, c
4$:	ld	(_sc_rows), a
	ld	a, (_sc_c)
	sub	0 (ix)
	ld	l, 4 (ix)
	ld	h, 5 (ix)
	add	a, l
	ld	l, a
	adc	a, h
	sub	l
	ld	h, a
	ld	a, (strip_row)
	or	a
	jr	z, 6$
	ld	b, a
	ld	e, 3 (ix)
	ld	d, #0
5$:	add	hl, de
	djnz	5$
6$:	ld	(_sc_text), hl
	ld	a, 3 (ix)
	ld	(_sc_stride), a
	ld	l, 6 (ix)
	ld	h, 7 (ix)
	ld	(_sc_shadow), hl
	call	_strip_apply
9$:	pop	bc
	ld	de, #8
	add	ix, de
	dec	b
	jp	nz, 1$
	pop	ix
	ret

; unsigned char ink_near(void): nonzero when the ink at cp_ink (a cell's
; first row) or its shadow reaches the cell: its 8 rows, the row above (bit 1
; of cp_flags) and the last column of the cell to its left (bit 0).
_ink_near::
	ld	hl, (_cp_ink)
	ld	a, (_cp_flags)
	ld	c, a
	ld	de, #-20
	xor	a
	bit	1, c
	jr	z, 1$
	push	hl
	add	hl, de
	or	(hl)
	bit	0, c
	jr	z, 0$
	dec	hl
	ld	b, a
	ld	a, (hl)
	and	#1
	or	b
0$:	pop	hl
1$:	ld	de, #20
	ld	b, #8
	bit	0, c
	jr	z, 3$
2$:	or	(hl)
	dec	hl
	ld	c, a
	ld	a, (hl)
	and	#1
	or	c
	inc	hl
	add	hl, de
	djnz	2$
	ret
3$:	or	(hl)
	add	hl, de
	djnz	3$
	ret

; void upload_cell(void): VRAM tile 1 + uc_cell gets the pool tile of uc_want
; (index & 0x7FFF, from bank uc_pool_bank on, 512 a bank, through slot 2) and
; the cell's name table entry (text.c nt_address) points to it with uc_want's
; palette (bit 15). The data is written at the pace upload.s upload_tile keeps.
_upload_cell::
	call	tile_address
	call	pool_tile
	ld	c, #0xBE
	ld	b, #32
1$:	outi
	jp	nz, 1$
nt_entry:
	ld	hl, (_uc_cell)
	add	hl, hl
	ld	de, #_nt_address
	add	hl, de
	ld	a, (hl)
	out	(0xBF), a
	inc	hl
	ld	a, (hl)
	or	#0x40
	out	(0xBF), a
	ld	hl, (uc_slot)
	ld	a, l
	out	(0xBE), a
	ld	a, (_uc_want + 1)
	and	#0x80
	rrca
	rrca
	rrca
	rrca
	or	h
	out	(0xBE), a
	ei
	ret

; Sets the VDP to write VRAM tile 1 + uc_cell (uc_slot), interrupts off.
tile_address:
	ld	hl, (_uc_cell)
	inc	hl
	ld	(uc_slot), hl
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
	ret

; HL = the pool tile of uc_want, its bank mapped in slot 2.
pool_tile:
	ld	hl, (_uc_want)
	ld	a, h
	and	#0x7F
	ld	h, a
	srl	a
	ld	b, a
	ld	a, (_uc_pool_bank)
	add	a, b
	ld	(0xFFFF), a
	ld	a, h
	and	#1
	ld	h, a
	add	hl, hl
	add	hl, hl
	add	hl, hl
	add	hl, hl
	add	hl, hl
	ld	a, h
	or	#0x80
	ld	h, a
	ret

; void check_cell(void): a name check cell (uc_cell, uc_want, its column sc_c and first line sc_cy): the
; pool tile, the strips over it (from bank uc_data_bank), the names' ink in slot 13 with the text's shadow,
; uploaded as upload_cell does.
_check_cell::
	call	pool_tile
	ld	de, #ck_tile
	ld	bc, #32
	ldir
	ld	hl, #ck_tile
	ld	(_cp_out), hl
	ld	a, (_uc_data_bank)
	ld	(0xFFFF), a
	call	_strips_cell
	call	cell_ink
	call	_ink_near
	or	a
	jr	z, 4$
	ld	hl, #_ov_masks
	ld	b, #24
	xor	a
3$:	ld	(hl), a
	inc	hl
	djnz	3$
	ld	hl, #ck_tile
	ld	(_cp_bg), hl
	ld	a, #0xFF
	ld	(_cp_select), a
	call	_overlay_cell
4$:	call	tile_address
	ld	hl, #ck_tile
	ld	c, #0xBE
	ld	b, #32
5$:	outi
	jp	nz, 5$
	jp	nt_entry

; cp_ink and cp_flags of the cell in column sc_c from line sc_cy.
cell_ink:
	ld	a, (_sc_cy)		; cp_ink: _ink + 20 * sc_cy + sc_c
	ld	l, a
	ld	h, #0
	add	hl, hl
	add	hl, hl
	ld	e, l
	ld	d, h
	add	hl, hl
	add	hl, hl
	add	hl, de
	ld	a, (_sc_c)
	ld	e, a
	ld	d, #0
	add	hl, de
	ld	de, #_ink
	add	hl, de
	ld	(_cp_ink), hl
	ld	b, #0
	ld	a, (_sc_c)
	or	a
	jr	z, 1$
	set	0, b
1$:	ld	a, (_sc_cy)
	or	a
	jr	z, 2$
	set	1, b
2$:	ld	a, b
	ld	(_cp_flags), a
	ret

; void ov_tile(void): VRAM tile ov_slot gets the pool tile of uc_want with ov_masks and the ink of the cell
; in column sc_c from line sc_cy (white, with the text's shadow) over it (the name entry).
_ov_tile::
	call	pool_tile
	ld	de, #ck_tile
	ld	bc, #32
	ldir
	call	cell_ink
	ld	hl, #ck_tile
	ld	(_cp_bg), hl
	ld	(_cp_out), hl
	xor	a
	ld	(_cp_select), a
	call	_overlay_cell
	ld	hl, (_ov_slot)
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
	ld	hl, #ck_tile
	ld	c, #0xBE
	ld	b, #32
1$:	outi
	jp	nz, 1$
	ei
	ret

; void name_row(unsigned int address, unsigned int slot): HL = the name table
; address of a row's first cell, DE = the VRAM tile of its first cell: 20
; entries for tiles slot..slot + 19 (palette 0), at the pace of upload_tile.
_name_row::
	di
	ld	a, l
	out	(0xBF), a
	ld	a, h
	or	#0x40
	out	(0xBF), a
	ex	de, hl
	ld	b, #20
1$:	ld	a, l
	out	(0xBE), a
	ld	a, h
	nop
	nop
	nop
	nop
	out	(0xBE), a
	inc	hl
	djnz	1$
	ei
	ret

; void ink_tiles(unsigned int slot, const unsigned char *ink): HL = the VRAM
; tile of a row's first cell, DE = the row's first ink byte: ink_count cells of
; the row as upload_ink_tile (tiles slot.. on), interrupts off for each.
_ink_tiles::
	ld	a, (_ink_count)
	ld	b, a
1$:	push	bc
	push	hl
	push	de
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
	ex	de, hl
	call	_upload_ink_tile
	ei
	pop	de
	pop	hl
	pop	bc
	inc	hl
	inc	de
	djnz	1$
	ret

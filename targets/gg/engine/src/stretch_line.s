; The stretch's line writer for stretch.c (bank 1, like it). Arguments in globals;
; IX and IY are kept.
	.module stretch_line

	.area	_DATA
_st_y::		.ds	1		; the display line (0-143)
_st_p::		.ds	1		; the picture line it shows (0xFF: black)
_st_bank::	.ds	1		; the bank of the picture's lines (gg_scene.stretch_data)

	.area	_BANK1

; void stretch_line(void): writes the tile row of display line st_y in the
; window's 20 cells (VRAM tiles 1 + cell, row st_y & 7) from line st_p of the
; picture (80 bytes a line from $8000 of st_bank, mapped into slot 2), or black
; (slot 14: planes 0, $FF, $FF, $FF). Interrupts are off for each cell's 4 bytes,
; written at least 26 cycles apart (the VDP's pace during the display).
_stretch_line::
	ld	a, (_st_y)
	ld	b, a
	rrca
	rrca
	rrca
	and	#0x1F			; the cell row r
	ld	l, a
	ld	h, #0
	add	hl, hl
	add	hl, hl
	ld	e, l
	ld	d, h			; 4r
	add	hl, hl
	add	hl, hl			; 16r
	add	hl, de
	inc	hl			; tile 1 + 20r
	add	hl, hl
	add	hl, hl
	add	hl, hl
	add	hl, hl
	add	hl, hl			; its address
	ld	a, b
	and	#7
	add	a, a
	add	a, a
	or	l
	ld	e, a
	ld	a, h
	or	#0x40
	ld	d, a			; de: the VDP's write command of column 0's row
	ld	a, (_st_p)
	cp	#0xFF
	jr	z, 5$
	ld	l, a
	ld	h, #0
	add	hl, hl
	add	hl, hl
	add	hl, hl
	add	hl, hl			; 16p
	ld	b, h
	ld	c, l
	add	hl, hl
	add	hl, hl			; 64p
	add	hl, bc
	set	7, h			; $8000 + 80p
	ld	a, (_st_bank)
	ld	(0xFFFF), a
	ld	c, #0xBE
	ld	b, #80			; outi counts the bytes: 4 a cell, 20 cells
1$:	di
	ld	a, e
	out	(0xBF), a
	ld	a, d
	out	(0xBF), a
	outi
	nop
	nop
	nop
	outi
	nop
	nop
	nop
	outi
	nop
	nop
	nop
	outi
	ei
	ret	z			; the 20th cell
	ld	a, e
	add	a, #32
	ld	e, a
	jr	nc, 1$
	inc	d
	jr	1$
5$:	ld	b, #20
6$:	di
	ld	a, e
	out	(0xBF), a
	ld	a, d
	out	(0xBF), a
	xor	a
	out	(0xBE), a
	ld	a, #0xFF
	nop
	nop
	nop
	nop
	out	(0xBE), a
	nop
	nop
	nop
	nop
	out	(0xBE), a
	nop
	nop
	nop
	nop
	out	(0xBE), a
	ei
	ld	a, e
	add	a, #32
	ld	e, a
	jr	nc, 7$
	inc	d
7$:	djnz	6$
	ret

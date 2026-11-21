; Screen change helpers for profile.c (sdcccall(1): first argument in HL, result in DE).
	.module upload
	.area	_CODE

; void upload_tile(const unsigned char *tile)
; Writes 32 bytes from (HL) to the VDP data port, 26 cycles apart: a rate the
; VDP accepts during the display too.
_upload_tile::
	ld	c, #0xBE
	ld	b, #32
1$:	outi
	jp	nz, 1$
	ret

; unsigned int find_changes(const unsigned int *target)
; Compares the 360 cells at HL with _profile_shown and writes the index of every cell
; that differs to _profile_changes, in screen order. Returns the count. About 80
; cycles a cell (28,000 for a screen) when nothing differs.
_find_changes::
	ld	de, #_profile_changes
	ld	(changes_end), de
	ld	de, #_profile_shown
	ld	c, #3
1$:	ld	b, #120
2$:	ld	a, (de)
	cp	(hl)
	jr	nz, 5$
	inc	hl
	inc	de
	ld	a, (de)
	cp	(hl)
	jr	nz, 4$
	inc	hl
	inc	de
3$:	djnz	2$
	dec	c
	jr	nz, 1$
	ld	hl, (changes_end)
	ld	de, #_profile_changes
	or	a
	sbc	hl, de
	srl	h
	rr	l
	ex	de, hl
	ret
4$:	dec	hl
	dec	de
5$:	push	bc
	push	hl
	push	de
	ex	de, hl
	ld	bc, #_profile_shown
	or	a
	sbc	hl, bc
	srl	h
	rr	l
	ex	de, hl
	ld	hl, (changes_end)
	ld	(hl), e
	inc	hl
	ld	(hl), d
	inc	hl
	ld	(changes_end), hl
	pop	de
	pop	hl
	pop	bc
	inc	hl
	inc	hl
	inc	de
	inc	de
	jr	3$

	.area	_DATA
changes_end:
	.ds	2

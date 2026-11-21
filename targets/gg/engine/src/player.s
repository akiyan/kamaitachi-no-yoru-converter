; Plays one frame of a VDP command stream (converter/gg/gg_video.py).
;
; Each command starts with a VDP control word (little-endian):
;   code 1 / 3 (VRAM / CRAM write): a length byte (1-255) and the data follow
;   code 2 (register write): no data
;   code 0: 0 = end of frame, 1 = 144 bytes of per-line scroll for the window
;           lines, 2 = one byte of scroll for the whole screen, 3 = continue at
;           the start of the next ROM bank
; The stream is read through slot 2 ($8000-$BFFF). Called with interrupts
; disabled, during VBlank.

	.module player
	.globl	_player_bank
	.globl	_player_ptr
	.globl	_line_scroll

	.area	_CODE
_player_frame::
	ld	a, (_player_bank)
	ld	(0xFFFF), a
	ld	hl, (_player_ptr)
	ld	c, #0xBF
next:
	ld	e, (hl)
	inc	hl
	ld	d, (hl)
	inc	hl
	ld	a, d
	and	#0xC0
	jr	z, own
	out	(c), e
	out	(c), d
	cp	#0x80
	jr	z, next			; register write
	ld	b, (hl)
	inc	hl
	dec	c			; data port
	otir
	inc	c
	jr	next
own:
	ld	a, e
	or	a
	jr	z, done
	dec	a
	jr	z, lines
	dec	a
	jr	z, uniform
	ld	a, (_player_bank)	; next bank
	inc	a
	ld	(_player_bank), a
	ld	(0xFFFF), a
	ld	hl, #0x8000
	jr	next
lines:
	ld	de, #_line_scroll + 24
	ld	bc, #144
	ldir
	ld	c, #0xBF
	jr	next
uniform:
	ld	a, (hl)
	inc	hl
	ld	(_line_scroll), a
	jr	next
done:
	ld	(_player_ptr), hl
	ret

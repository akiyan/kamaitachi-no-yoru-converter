; The wave's line writer for wave.c (bank 1, like it). Arguments in globals; IX is kept.
	.module wave_line

	.area	_DATA
_wave_at::	.ds	1		; the frame: added to each line's phase
_wave_page::	.ds	1		; the amplitude's page of scroll values: its high byte
_wave_phase::	.ds	2		; the display lines' phases (gg_scene.wave_data)

	.area	_BANK1

; void wave_lines(void): the scroll of display lines 24 + y and 25 + y (y even), the
; page's value at wave_at + the phase of line y (the page holds its 128 values twice:
; no mask). The line interrupt comes every other line (wave.c), after the odd ones:
; each pair shows the value written for its first line, so both hold it. The page and
; the phases are read through slot 2 (wave.c maps the bank).
_wave_lines::
	push	ix
	ld	ix, #_line_scroll + 24
	ld	de, (_wave_phase)
	ld	a, (_wave_page)
	ld	h, a
	ld	a, (_wave_at)
	ld	c, a
	ld	b, #72
1$:	ld	a, (de)
	inc	de
	inc	de
	add	a, c
	ld	l, a
	ld	a, (hl)
	ld	0 (ix), a
	ld	1 (ix), a
	inc	ix
	inc	ix
	djnz	1$
	pop	ix
	ret

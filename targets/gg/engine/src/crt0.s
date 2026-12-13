; Game Gear start-up, the interrupt handler and the C runtime's initialization.
;
; The interrupt handler serves two sources:
; - line interrupts (enabled while a frame uses per-line scroll): write the next
;   line's horizontal scroll from (HL') and advance HL'.
; - the frame interrupt at the start of VBlank: write line 0's scroll, point HL'
;   at line 1, count the frame, set vblank_flag, play a frame of the music
;   and the sound effects (psg.s) and move the snow on (draw.s snow_vblank).
; The main program does not use the alternate registers.

	.module crt0
	.globl	_main
	.globl	_vblank_count
	.globl	_vblank_flag
	.globl	_line_scroll
	.globl	_sound_frame
	.globl	_snow_vblank
	.globl	_pad_now, _pad_pressed

	.area	_HEADER (ABS)
	.org	0x0000
	di
	im	1
	ld	sp, #0xDFF0
	jp	init

	.org	0x0038
	ex	af, af'
	in	a, (0xBF)		; reading the status acknowledges both interrupts
	or	a
	jp	m, vblank		; bit 7: frame interrupt
	exx				; a line ends: the next one's scroll, by the V counter (a line
	in	a, (0x7E)		; interrupt held back while interrupts were off still finds its line)
	inc	a
	add	a, #<_line_scroll
	ld	l, a
	ld	a, #>_line_scroll
	adc	a, #0
	ld	h, a
	ld	a, (hl)
	out	(0xBF), a
	ld	a, #0x88		; register 8: horizontal scroll
	out	(0xBF), a
	exx
	ex	af, af'
	ei
	reti

	.org	0x0066
	retn

	.area	_HOME
	.area	_CODE
	.area	_INITIALIZER
	.area	_GSINIT
	.area	_GSFINAL
	.area	_DATA
_pad_now::	.ds	1		; the buttons the frame interrupt last read
_pad_pressed::	.ds	1		; those newly pressed since the program cleared this
	.area	_INITIALIZED
	.area	_BSEG
	.area	_BSS
	.area	_HEAP

	.area	_CODE
init:
	; Sega mapper: banks 0, 1 and 2 in slots 0-2, no cartridge RAM.
	xor	a
	ld	(0xFFFC), a
	ld	(0xFFFD), a
	inc	a
	ld	(0xFFFE), a
	inc	a
	ld	(0xFFFF), a
	; Clear the work RAM below the stack and the mapper registers.
	ld	hl, #0xC000
	ld	de, #0xC001
	ld	bc, #0x1FEF
	ld	(hl), #0
	ldir
	call	gsinit
	call	_main
1$:	jr	1$

vblank:
	exx
	ld	hl, #_line_scroll
	ld	a, (hl)
	out	(0xBF), a
	ld	a, #0x88
	out	(0xBF), a
	inc	hl
	exx
	push	hl
	ld	hl, (_vblank_count)
	inc	hl
	ld	(_vblank_count), hl
	pop	hl
	ld	a, #1
	ld	(_vblank_flag), a
	push	bc
	push	de
	push	hl
	; The pad every frame, and the buttons newly pressed kept until the program looks
	; (2026-12-13): a frame() of a busy stretch can span several frames of the console, and a press
	; shorter than that was lost, which left the Game Gear a wait behind the source.
	in	a, (0xDC)
	cpl
	and	#0x3F
	ld	c, a
	in	a, (0x00)
	cpl
	and	#0x80
	or	c
	ld	c, a
	ld	a, (_pad_now)
	cpl
	and	c
	ld	hl, #_pad_pressed
	or	(hl)
	ld	(hl), a
	ld	a, c
	ld	(_pad_now), a
	call	_sound_frame
	call	_snow_vblank
	pop	hl
	pop	de
	pop	bc
	ex	af, af'
	ei
	reti

	.area	_GSINIT
gsinit:
	ld	bc, #l__INITIALIZER
	ld	a, b
	or	a, c
	jr	z, 2$
	ld	de, #s__INITIALIZED
	ld	hl, #s__INITIALIZER
	ldir
2$:
	.area	_GSFINAL
	ret

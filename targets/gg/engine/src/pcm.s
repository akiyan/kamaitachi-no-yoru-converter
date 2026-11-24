; PSG PCM one-shot. During playback the caller's picture stays on screen and
; the frame interrupt still advances the song and effects on the other channels.
	.module pcm
	.globl _sound_top
	.globl _sound_recompute

	.area _BANK1
; pcm_play(bank, address, count), SDCC stack arguments. Slot 1 is bank 1.
; The caller has disabled IRQs; return with IRQs disabled for its mapper write.
_pcm_play::
	ld	hl, #2
	add	hl, sp
	ld	a, (0xFFFF)
	ld	b, (hl)
	push	af
	ld	a, b
	ld	(0xFFFF), a
	inc	hl
	ld	e, (hl)
	inc	hl
	ld	d, (hl)
	inc	hl
	ld	a, (hl)
	inc	hl
	ld	h, (hl)
	ld	l, a
	ex	de, hl			; HL: samples, DE: nonzero count
	ld	a, #0xFF
	ld	(_sound_top), a		; no frame-stream layer owns square 0
	ld	a, #0x9F
	out	(0x7F), a
	ld	a, #0x81		; period 1, above the audible range
	out	(0x7F), a
	xor	a
	out	(0x7F), a
	ei
	call	play
	di
	pop	af
	ld	(0xFFFF), a
	xor	a
	ld	(_sound_top), a
	inc	a
	jp	_sound_recompute	; return square 0 to the current layer

play:
	ld	a, (hl)
	out	(0x7F), a		; a full volume latch, even across frame IRQs
	inc	hl
	dec	de
	ld	a, d
	or	e
	ret	z
	ld	b, #30
1$:	djnz	1$
	jr	play			; 447 cycles between writes outside IRQs

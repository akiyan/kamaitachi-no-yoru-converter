; The PSG player: the music and the sound effects, one frame per frame
; interrupt, so they keep their timing when the main loop is slow.
;
; Three layers play streams in gg_music.py's format: 0 the song, 1 a looping
; effect, 2 a one-shot effect (or a loop over layer 1's, sound.c). Stream bytes: 0x80-0xFF a PSG byte (a tone
; period's latch is followed by its data byte), 0x01-0x7E end of the frame's
; group and frames to the next group, 0x00 the end (back to the loop start, or
; the layer stops when it has none), 0x7F the next bank's start. Streams are
; read through slot 2; the slot's bank is put back before returning.
;
; Each layer keeps the registers it has written. A channel plays one layer
; (sound_top): the one-shot effect on the channels of its mask, else the
; looping effect on the channels of its mask unless the song that plays uses
; one of them, else the song. The song's mask is the parts it uses anywhere
; (gg_music.channels), so such a loop is silent through the song's rests too,
; until the song stops. Writes of the other layers only update their copy. When
; a layer starts or stops, sound_recompute writes the registers of the layers
; that now have its channels and the loop's again. While pcm.s plays, it
; marks square 0's owner as 0xFF; the other channels keep their usual owners.
; The song's attenuations add music_fade_atten, the attenuation of the fade
; level (music_level, 8.8, 0-128, through music_fade_table); a ramp moves the
; level to music_target in music_ramp frames and stops the song at the end
; when music_end is set.

	.module psg
	.globl	_music_fade_table

LAYER = 21			; bytes of a layer
L_WAIT = 0			; frames to the next group; 0: stopped
L_BANK = 1
L_PTR = 2
L_LOOP_BANK = 4			; 0: no loop
L_LOOP_PTR = 5
L_MASK = 7			; channels it plays (bit n: channel n)
L_TONE = 8			; latch and data byte of the periods of channels 0-2
L_NOISE = 14			; the noise register's byte (0: not written)
L_ATTEN = 15			; attenuation of channels 0-3
L_ELAPSED = 19			; frames since it started

	.area	_DATA
_sound_layers::		.ds	3 * LAYER
_sound_top::		.ds	4	; the layer each channel plays
_music_level::		.ds	2
_music_step::		.ds	2
_music_ramp::		.ds	2
_music_target::		.ds	1
_music_end::		.ds	1
_music_fade_atten::	.ds	1
layer_index:		.ds	1
released:		.ds	1
recompute_mask:		.ds	1

	.area	_CODE
; void sound_frame(void): the fade, then a frame of every layer. Called from
; the frame interrupt; uses AF, BC, DE, HL (IX is kept).
_sound_frame::
	push	ix
	ld	hl, (_music_ramp)
	ld	a, h
	or	l
	jr	z, 3$
	dec	hl
	ld	(_music_ramp), hl
	ld	a, h
	or	l
	jr	nz, 1$
	ld	a, (_music_target)	; the ramp's last frame: the exact level
	ld	h, a
	ld	l, #0
	jr	2$
1$:	ld	hl, (_music_level)
	ld	de, (_music_step)
	add	hl, de
2$:	ld	(_music_level), hl
	call	_music_volumes
	ld	hl, (_music_ramp)
	ld	a, h
	or	l
	jr	nz, 3$
	ld	a, (_music_end)
	or	a
	call	nz, _music_silence
3$:	xor	a
	ld	(released), a
	ld	ix, #_sound_layers
	call	layer_frame
	ld	ix, #_sound_layers + LAYER
	ld	a, #1
	call	layer_frame
	ld	ix, #_sound_layers + 2 * LAYER
	ld	a, #2
	call	layer_frame
	ld	a, (released)
	or	a
	call	nz, recompute
	pop	ix
	ret

; A frame of layer A at IX.
layer_frame:
	ld	(layer_index), a
	ld	a, L_WAIT(ix)
	or	a
	ret	z
	inc	L_ELAPSED(ix)
	jr	nz, 1$
	inc	L_ELAPSED+1(ix)
1$:	dec	L_WAIT(ix)
	ret	nz
	ld	a, (0xFFFF)
	push	af
	ld	a, L_BANK(ix)
	ld	(0xFFFF), a
	ld	l, L_PTR(ix)
	ld	h, L_PTR+1(ix)
next:
	ld	a, (hl)
	inc	hl
	or	a
	jp	m, write
	jr	z, end
	cp	#0x7F
	jr	z, bank
	ld	L_WAIT(ix), a
	ld	L_PTR(ix), l
	ld	L_PTR+1(ix), h
	pop	af
	ld	(0xFFFF), a
	ret
end:
	ld	a, L_LOOP_BANK(ix)
	or	a
	jr	z, finish
	ld	L_BANK(ix), a
	ld	(0xFFFF), a
	ld	l, L_LOOP_PTR(ix)
	ld	h, L_LOOP_PTR+1(ix)
	jr	next
finish:
	ld	L_WAIT(ix), #0		; stops; its channels go back down after the layers
	ld	a, (released)
	or	L_MASK(ix)
	ld	(released), a
	pop	af
	ld	(0xFFFF), a
	ret
bank:
	inc	L_BANK(ix)
	ld	a, L_BANK(ix)
	ld	(0xFFFF), a
	ld	hl, #0x8000
	jr	next

write:
	ld	b, a			; the PSG byte
	rlca
	rlca
	rlca
	and	#3
	ld	c, a			; its channel
	bit	4, b
	jr	nz, volume
	cp	#3
	jr	z, noise
	ld	a, (hl)			; a period: the data byte follows
	inc	hl
	push	hl
	push	ix
	pop	hl
	ld	e, c
	sla	e
	ld	d, #0
	add	hl, de
	ld	de, #L_TONE
	add	hl, de
	ld	(hl), b
	inc	hl
	ld	(hl), a
	pop	hl
	ld	e, a
	call	mine
	jp	nz, next
	ld	a, b
	out	(0x7F), a
	ld	a, e
	out	(0x7F), a
	jp	next
noise:
	ld	L_NOISE(ix), b
	call	mine
	jp	nz, next
	ld	a, b
	out	(0x7F), a
	jp	next
volume:
	push	hl
	push	ix
	pop	hl
	ld	e, c
	ld	d, #0
	add	hl, de
	ld	de, #L_ATTEN
	add	hl, de
	ld	a, b
	and	#0x0F
	ld	(hl), a
	pop	hl
	call	mine
	jp	nz, next
	ld	a, c
	call	attenuation
	jp	next

; Z: channel C plays layer_index. Keeps BC, DE, HL.
mine:
	push	hl
	ld	hl, #_sound_top
	ld	a, l
	add	a, c
	ld	l, a
	ld	a, h
	adc	a, #0
	ld	h, a
	ld	a, (layer_index)
	cp	(hl)
	pop	hl
	ret

; Writes channel A's attenuation of layer layer_index at IX (the song's with
; the fade). Keeps BC, HL.
attenuation:
	push	hl
	push	af			; the channel
	ld	e, a
	ld	d, #0
	push	ix
	pop	hl
	add	hl, de
	ld	de, #L_ATTEN
	add	hl, de
	ld	d, (hl)
	ld	a, (layer_index)
	or	a
	ld	a, d
	jr	nz, 1$
	ld	a, (_music_fade_atten)
	add	a, d
	cp	#16
	jr	c, 1$
	ld	a, #15
1$:	ld	d, a
	pop	af			; %1cc1aaaa
	rrca
	rrca
	rrca
	or	#0x90
	or	d
	out	(0x7F), a
	pop	hl
	ret

; Carry: bit C of A. Keeps BC, DE, HL.
bit_c:
	push	bc
	inc	c
1$:	rrca
	dec	c
	jr	nz, 1$
	pop	bc
	ret

; void sound_recompute(unsigned char mask): for the channels in mask, the
; layers that now have them (above) play them; their registers are written
; again. Keeps IX.
_sound_recompute::
	ld	(released), a
recompute:
	push	ix
	ld	a, (released)
	ld	(recompute_mask), a
	ld	c, #0
	ld	a, (_sound_top)
	inc	a
	jr	z, 5$			; PCM owns square 0
1$:	ld	a, (recompute_mask)
	call	bit_c
	jr	nc, 5$
	ld	b, #0
	ld	a, (_sound_layers + LAYER + L_WAIT)
	or	a
	jr	z, 2$
	ld	a, (_sound_layers + LAYER + L_MASK)
	call	bit_c
	jr	nc, 2$
	ld	a, (_sound_layers + L_WAIT)
	or	a
	jr	z, 6$			; no song
	ld	a, (_sound_layers + L_MASK)
	ld	hl, #_sound_layers + LAYER + L_MASK
	and	(hl)
	jr	nz, 2$			; the song uses the loop's parts
6$:	ld	b, #1
2$:	ld	a, (_sound_layers + 2 * LAYER + L_WAIT)
	or	a
	jr	z, 3$
	ld	a, (_sound_layers + 2 * LAYER + L_MASK)
	call	bit_c
	jr	nc, 3$
	ld	b, #2
3$:	ld	hl, #_sound_top
	ld	e, c
	ld	d, #0
	add	hl, de
	ld	(hl), b
	push	bc
	call	restore_channel
	pop	bc
5$:	inc	c
	ld	a, c
	cp	#4
	jr	nz, 1$
	xor	a
	ld	(released), a
	pop	ix
	ret

; Writes channel C as the layer that plays it has it. Uses IX.
restore_channel:
	ld	hl, #_sound_top
	ld	e, c
	ld	d, #0
	add	hl, de
	ld	a, (hl)
	ld	(layer_index), a
	ld	ix, #_sound_layers
	ld	de, #LAYER
	or	a
	jr	z, 2$
	ld	b, a
1$:	add	ix, de
	djnz	1$
2$:	ld	a, c
	cp	#3
	jr	z, 3$
	push	ix
	pop	hl
	ld	e, c
	sla	e
	ld	d, #0
	add	hl, de
	ld	de, #L_TONE
	add	hl, de
	ld	a, (hl)
	or	a
	jr	z, 4$			; never written
	out	(0x7F), a
	inc	hl
	ld	a, (hl)
	out	(0x7F), a
	jr	4$
3$:	ld	a, L_NOISE(ix)
	or	a
	jr	z, 4$
	out	(0x7F), a
4$:	ld	a, c
	jp	attenuation

; void music_volumes(void): music_fade_atten from music_level, and the song's
; attenuations written again if it changed. Keeps IX.
_music_volumes::
	ld	a, (_music_level + 1)
	ld	e, a
	ld	d, #0
	ld	hl, #_music_fade_table
	add	hl, de
	ld	a, (hl)
	ld	hl, #_music_fade_atten
	cp	(hl)
	ret	z
	ld	(hl), a
music_restore:
	push	ix
	push	bc
	ld	ix, #_sound_layers
	xor	a
	ld	(layer_index), a
	ld	c, a
1$:	call	mine
	jr	nz, 2$
	ld	a, c
	call	attenuation
2$:	inc	c
	ld	a, c
	cp	#4
	jr	nz, 1$
	pop	bc
	pop	ix
	ret

; void music_silence(void): stops the song and silences the channels it plays;
; a loop has its own again.
_music_silence::
	xor	a
	ld	(_sound_layers + L_WAIT), a
	ld	hl, #_sound_layers + L_ATTEN
	ld	b, #4
1$:	ld	(hl), #15
	inc	hl
	djnz	1$
	ld	hl, #0
	ld	(_music_ramp), hl
	call	music_restore
	ld	a, (_sound_layers + LAYER + L_WAIT)
	or	a
	ret	z
	ld	a, (_sound_layers + LAYER + L_MASK)
	jp	_sound_recompute

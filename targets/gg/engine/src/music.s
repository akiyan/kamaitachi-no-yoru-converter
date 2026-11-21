; Music: plays the converter's PSG stream (converter/gg/gg_music.py) one frame
; per frame interrupt, so the song keeps its tempo when the main loop is slow.
;
; Stream bytes: 0x80-0xFF a PSG byte (a tone period's latch is followed by its
; data byte), 0x01-0x7E end of the frame's group and frames to the next group,
; 0x00 back to the song's start, 0x7F the next bank's start. The stream is read
; through slot 2; the slot's bank is put back before returning.
;
; The song's registers are kept here (music_tone, music_noise, music_atten). A
; channel whose bit is set in sound_owned belongs to the sound effects: the song
; only keeps its state. Every attenuation written adds music_fade_atten, the
; attenuation of the fade level (music_level, 8.8, 0-128, through
; music_fade_table); a ramp moves the level to music_target in music_ramp
; frames and stops the song at the end when music_end is set.

	.module music
	.globl	_music_fade_table

	.area	_DATA
_music_wait::		.ds	1	; frames to the next group; 0: no song
_music_bank::		.ds	1
_music_ptr::		.ds	2
_music_start_bank::	.ds	1
_music_start_ptr::	.ds	2
_music_tone::		.ds	6	; latch and data byte of the periods of channels 0-2
_music_noise::		.ds	1	; the noise register's byte
_music_atten::		.ds	4	; attenuation of channels 0-3, without the fade
_music_level::		.ds	2
_music_step::		.ds	2
_music_ramp::		.ds	2
_music_target::		.ds	1
_music_end::		.ds	1
_music_fade_atten::	.ds	1
_sound_owned::		.ds	1

	.area	_CODE
; void music_frame(void): the fade and the song's next frame. Called from the
; frame interrupt; uses AF, BC, DE and HL.
_music_frame::
	ld	hl, (_music_ramp)
	ld	a, h
	or	l
	jr	z, stream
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
	jr	nz, stream
	ld	a, (_music_end)
	or	a
	jr	z, stream
	jp	_music_silence
stream:
	ld	a, (_music_wait)
	or	a
	ret	z
	dec	a
	ld	(_music_wait), a
	ret	nz
	ld	a, (0xFFFF)
	push	af
	ld	a, (_music_bank)
	ld	(0xFFFF), a
	ld	hl, (_music_ptr)
next:
	ld	a, (hl)
	inc	hl
	or	a
	jp	m, write
	jr	z, loop
	cp	#0x7F
	jr	z, bank
	ld	(_music_wait), a
	ld	(_music_ptr), hl
	pop	af
	ld	(0xFFFF), a
	ret
loop:
	ld	a, (_music_start_bank)
	ld	(_music_bank), a
	ld	(0xFFFF), a
	ld	hl, (_music_start_ptr)
	jr	next
bank:
	ld	a, (_music_bank)
	inc	a
	ld	(_music_bank), a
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
	ld	hl, #_music_tone
	ld	e, c
	sla	e
	ld	d, #0
	add	hl, de
	ld	(hl), b
	inc	hl
	ld	(hl), a
	pop	hl
	ld	e, a
	call	owned
	jp	c, next
	ld	a, b
	out	(0x7F), a
	ld	a, e
	out	(0x7F), a
	jp	next
noise:
	ld	a, b
	ld	(_music_noise), a
	call	owned
	jp	c, next
	out	(0x7F), a
	jp	next
volume:
	push	hl
	ld	hl, #_music_atten
	ld	e, c
	ld	d, #0
	add	hl, de
	ld	a, b
	and	#0x0F
	ld	(hl), a
	pop	hl
	call	owned
	jp	c, next
	ld	a, c
	call	attenuation
	jp	next

; carry = bit C of sound_owned; keeps A, BC, DE, HL.
owned:
	push	af
	push	bc
	ld	a, (_sound_owned)
	inc	c
1$:	rrca
	dec	c
	jr	nz, 1$
	pop	bc
	jr	c, 2$
	pop	af
	or	a			; clear the carry
	ret
2$:	pop	af
	scf
	ret

; Writes channel A's attenuation plus the fade. Keeps B, C, HL.
attenuation:
	push	hl
	ld	e, a
	ld	d, #0
	ld	hl, #_music_atten
	add	hl, de
	ld	a, (_music_fade_atten)
	add	a, (hl)
	cp	#16
	jr	c, 1$
	ld	a, #15
1$:	ld	d, a
	ld	a, e			; %1cc1aaaa
	rrca
	rrca
	rrca
	or	#0x90
	or	d
	out	(0x7F), a
	pop	hl
	ret

; void music_volumes(void): music_fade from music_level, and the
; attenuation of every channel the song has written again if it changed.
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
	; fall through
; void music_restore(void): writes the song's attenuations of the channels the
; sound effects do not have.
_music_restore::
	push	bc
	ld	c, #0
1$:	call	owned
	jr	c, 2$
	ld	a, c
	call	attenuation
2$:	inc	c
	ld	a, c
	cp	#4
	jr	nz, 1$
	pop	bc
	ret

; void music_silence(void): stops the song and silences its channels.
_music_silence::
	xor	a
	ld	(_music_wait), a
	ld	hl, #_music_atten
	ld	b, #4
1$:	ld	(hl), #15
	inc	hl
	djnz	1$
	ld	hl, #0
	ld	(_music_ramp), hl
	jr	_music_restore

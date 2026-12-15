; A Game Gear music player with a keyboard, song list and a level meter for each PSG channel
; (build.py draws the tiles; gg_player.py supplies the songs).
;
; It plays songs in the stream format of the game's runtime (converter/gg/gg_music.py: 0x80-0xFF a
; PSG byte, a tone period's latch followed by its data byte; 0x01-0x7E the frames to the next group;
; 0x00 the end, back to the loop point or, for a song that ends, the stop; 0x7F the next bank's
; start), a group a frame as psg.s does, from bank 2 on through slot 2. Each frame it shows, for the
; three squares and the noise, the note (from the tone period; for the periodic noise at square 3's
; rate, the note it plays) and a bar of the volume (15 less the attenuation), the time since the
; song started and how many times it has gone back to its loop point.
;
; Up/down: one song, left/right: a page, 1: play from the start, 2: stop.
; In album mode the first loop leads into a fade and a gap, then the next song.
;
; Bank 0 holds the code and patterns. Bank 1 holds the descriptor at $4000, the
; screen's name table, the note records, the palette, the song
; table and the songs' names; the Sega header is at $7FF0. Interrupts stay off: the main loop waits
; for the VBlank flag.

	.module	music_player
	.area	PLAYER (ABS)

D_TILES_BYTES	= 0x4000	; word
D_TILES		= 0x4002	; word: address
D_MAP		= 0x4004	; word: 32 x 24 cells
D_PERIODS	= 0x4006	; word: record number per period (tone, then periodic bass)
D_NOISE		= 0x4008	; word: record number per noise setting
D_CRAM		= 0x400A	; word: 32 colours
D_SONGS		= 0x400C	; word: 8 bytes a song: bank, start, loop bank ($FF: it ends), loop, name
D_RECORDS	= 0x400E	; word: 8 bytes per note (3 glyphs, X, Y, padding)
D_METERS	= 0x4010	; word: four tiles by channel and attenuation
D_STOP		= 0x4012	; word: four tiles to replace PLAY
D_COUNT		= 0x4014
D_AUTOPLAY	= 0x4015
D_ALBUM		= 0x4016
D_TAIL		= 0x4017
D_GAP		= 0x4018
D_MARKER	= 0x4019	; add the mask of the channels playing the note
D_ARROW		= 0x401A
D_SPACE		= 0x401B
D_ZERO		= 0x401C
D_COLON		= 0x401D
D_BAND_ZERO	= 0x401E
D_TIME		= 0x401F	; VDP write commands
D_LOOPS		= 0x4021
D_BROWSER	= 0x4023
D_BARS		= 0x4025
D_LABELS	= 0x4027
ROWS		= 8

BANK		= 0xC000
PTR		= 0xC001
WAIT		= 0xC003
PLAYING		= 0xC004
PERIOD		= 0xC005	; 3 words
ATTEN		= 0xC00B	; 4 bytes
NOISE		= 0xC00F
FCOUNT		= 0xC010
SECONDS		= 0xC011
MINUTES		= 0xC012
LOOPS		= 0xC013
CURSOR		= 0xC015
CURRENT		= 0xC021	; the song that plays (its track number less 1)
PAD		= 0xC016	; the buttons held last frame
LOOP_BANK	= 0xC017
LOOP_PTR	= 0xC018	; word
NAME		= 0xC01A	; word
LIST_DIRTY	= 0xC01C
FIRST		= 0xC01D
AUTOWAIT	= 0xC01E
REPEAT_AT	= 0xC01F
ROW_SONG	= 0xC020
TAIL		= 0xC022
GAP		= 0xC023
FADE		= 0xC024
RAW		= 0xC025	; four unscaled attenuations
KEYS		= 0xC029	; four record numbers
SPR_Y		= 0xC030	; four Y coordinates and terminator
SPR_XT		= 0xC035	; four pairs: X, pattern
BARS		= 0xC040	; 4 rows of 4 name table entries
LABELS		= 0xC060	; 4 labels of 3 entries
BROWSER		= 0xC100	; 3 banner rows and 8 list rows, 40 bytes each

	.org	0x0000
	di
	im	1
	ld	sp, #0xDFF0
	jp	init

	.org	0x0038
	reti

	.org	0x0066
	retn

	.org	0x0100
init:
	xor	a
	ld	(0xFFFC), a
	ld	(0xFFFD), a
	inc	a
	ld	(0xFFFE), a
	inc	a
	ld	(0xFFFF), a
	ld	hl, #0xC000		; work RAM
	ld	de, #0xC001
	ld	bc, #0x00FF
	ld	(hl), #0
	ldir
	call	silence			; the PSG's channels may start loud
	ld	a, #0xFF
	out	(0x06), a		; every channel to both speakers
	ld	hl, #registers
	ld	b, #11
	ld	c, #0x80
1$:	ld	a, (hl)
	out	(0xBF), a
	ld	a, c
	out	(0xBF), a
	inc	hl
	inc	c
	djnz	1$
	xor	a			; VRAM from 0: clear
	out	(0xBF), a
	ld	a, #0x40
	out	(0xBF), a
	ld	bc, #0x4000
2$:	xor	a
	out	(0xBE), a
	dec	bc
	ld	a, b
	or	c
	jr	nz, 2$
	xor	a			; the tiles from 0
	out	(0xBF), a
	ld	a, #0x40
	out	(0xBF), a
	ld	hl, (D_TILES)
	ld	bc, (D_TILES_BYTES)
	call	copy
	xor	a			; the name table at $3800
	out	(0xBF), a
	ld	a, #0x78
	out	(0xBF), a
	ld	hl, (D_MAP)
	ld	bc, #32 * 24 * 2
	call	copy
	ld	a, #0xD0
	ld	(SPR_Y + 4), a
	xor	a			; CRAM
	out	(0xBF), a
	ld	a, #0xC0
	out	(0xBF), a
	ld	hl, (D_CRAM)
	ld	bc, #64
	call	copy
	ld	a, (D_AUTOPLAY)
	ld	(AUTOWAIT), a
	call	dirty
	call	browser
	call	prepare
	call	draw
	ld	a, #0xC0		; display on, no interrupts
	out	(0xBF), a
	ld	a, #0x81
	out	(0xBF), a
main:
	in	a, (0xBF)		; the VBlank flag (reading clears it)
	or	a
	jp	p, main
	call	draw
	call	pad
	call	autoplay
	call	play
	call	clock
	call	prepare
	ld	a, (LIST_DIRTY)
	or	a
	call	nz, browser
	jr	main

copy:
	ld	a, (hl)
	out	(0xBE), a
	inc	hl
	dec	bc
	ld	a, b
	or	c
	jr	nz, copy
	ret

silence:
	ld	a, #0x9F
	out	(0x7F), a
	ld	a, #0xBF
	out	(0x7F), a
	ld	a, #0xDF
	out	(0x7F), a
	ld	a, #0xFF
	out	(0x7F), a
	ld	hl, #ATTEN
	ld	de, #RAW
	ld	b, #4
	ld	a, #15
1$:	ld	(hl), a
	ld	(de), a
	inc	de
	inc	hl
	djnz	1$
	ret

; HL: the song table's entry of song A.
entry:
	ld	l, a
	ld	h, #0
	add	hl, hl
	add	hl, hl
	add	hl, hl
	ld	de, (D_SONGS)
	add	hl, de
	ret

; Only the directions repeat, after 18 frames and every 5 frames thereafter.
pad:
	in	a, (0xDC)
	cpl
	and	#0x3F
	ld	b, a
	ld	a, (PAD)
	xor	b
	ld	c, a
	ld	a, b
	ld	(PAD), a
	and	c
	ld	d, a
	ld	a, c
	and	#15
	jr	z, 1$
	ld	a, #18
	ld	(REPEAT_AT), a
	jr	2$
1$:	ld	a, b
	and	#15
	jr	z, 2$
	ld	hl, #REPEAT_AT
	dec	(hl)
	jr	nz, 2$
	ld	(hl), #5
	or	d
	ld	d, a
2$:	bit	5, d
	jp	nz, stop
	ld	a, (CURSOR)
	bit	4, d
	jp	nz, start
	bit	0, d
	jr	z, 3$
	or	a
	ret	z
	dec	a
	jr	reveal
3$:	bit	1, d
	jr	z, 4$
	inc	a
	jr	clamp
4$:	bit	2, d
	jr	z, 6$
	ld	a, (FIRST)
	sub	#ROWS
	jr	nc, 5$
	xor	a
5$:	ld	(FIRST), a
	ld	a, (CURSOR)
	sub	#ROWS
	jr	nc, reveal
	xor	a
	jr	reveal
6$:	bit	3, d
	ret	z
	ld	a, (FIRST)
	add	a, #ROWS
	ld	b, a
	ld	a, (D_COUNT)
	sub	#ROWS
	jr	nc, 8$
	xor	a
8$:
	cp	b
	jr	c, 7$
	ld	a, b
7$:	ld	(FIRST), a
	ld	a, (CURSOR)
	add	a, #ROWS
clamp:
	ld	hl, #D_COUNT
	cp	(hl)
	jr	c, reveal
	ld	a, (hl)
	dec	a
reveal:
	ld	(CURSOR), a
	ld	hl, #FIRST
	cp	(hl)
	jr	nc, 1$
	ld	(hl), a
1$:	sub	(hl)
	cp	#ROWS
	jr	c, dirty
	ld	a, (CURSOR)
	sub	#ROWS - 1
	ld	(hl), a
dirty:
	ld	a, #1
	ld	(LIST_DIRTY), a
	ret

autoplay:
	ld	hl, #GAP
	ld	a, (hl)
	or	a
	jr	z, 1$
	dec	(hl)
	ret	nz
	ld	a, (CURRENT)
	inc	a
	ld	hl, #D_COUNT
	cp	(hl)
	jp	nc, stop
	ld	a, (CURRENT)
	ld	hl, #CURSOR
	cp	(hl)
	jr	z, 4$
	inc	a
	jr	start			; leave someone browsing where they are
4$:	inc	a
	call	reveal
	ld	a, (CURSOR)
	jr	start
1$:	ld	hl, #TAIL
	ld	a, (hl)
	or	a
	jr	z, 2$
	dec	(hl)
	jp	z, gap
	ld	a, (hl)
	cp	#113			; remaining 112,104,...,8: add one step
	ret	nc
	and	#7
	ret	nz
	ld	hl, #FADE
	inc	(hl)
	ld	e, #0
3$:	ld	d, #0
	ld	hl, #RAW
	add	hl, de
	ld	a, (hl)
	call	level
	inc	e
	ld	a, e
	cp	#4
	jr	nz, 3$
	ret
2$:
	ld	a, (AUTOWAIT)
	or	a
	ret	z
	dec	a
	ld	(AUTOWAIT), a
	ret	nz
	xor	a
	; fall through: the first song

; Song A from its start.
start:
	ld	(CURRENT), a
	call	entry
	ld	a, (hl)
	ld	(BANK), a
	inc	hl
	ld	e, (hl)
	inc	hl
	ld	d, (hl)
	inc	hl
	ld	(PTR), de
	ld	a, (hl)
	ld	(LOOP_BANK), a
	inc	hl
	ld	e, (hl)
	inc	hl
	ld	d, (hl)
	inc	hl
	ld	(LOOP_PTR), de
	ld	e, (hl)
	inc	hl
	ld	d, (hl)
	ld	(NAME), de
	call	reset
	xor	a
	inc	a
	ld	(WAIT), a
	ld	(PLAYING), a
	jp	dirty

stop:
	call	reset
	jp	dirty
reset:
	xor	a
	ld	(PLAYING), a
	ld	(LOOPS), a
	ld	(FCOUNT), a
	ld	(SECONDS), a
	ld	(MINUTES), a
	ld	(AUTOWAIT), a
	ld	(TAIL), a
	ld	(GAP), a
	ld	(FADE), a
	jp	silence

gap:
	ld	a, (D_GAP)
	ld	(GAP), a
	jp	silence

; A frame of the song, as psg.s's layer_frame.
play:
	ld	a, (GAP)
	or	a
	ret	nz
	ld	a, (PLAYING)
	or	a
	ret	z
	ld	a, (WAIT)
	dec	a
	ld	(WAIT), a
	ret	nz
	ld	a, (BANK)
	ld	(0xFFFF), a
	ld	hl, (PTR)
next:
	ld	a, (hl)
	inc	hl
	or	a
	jp	m, write
	jr	z, end
	cp	#0x7F
	jr	z, bank
	ld	(WAIT), a
	ld	(PTR), hl
	ret
end:
	ld	a, (D_ALBUM)
	or	a
	jr	z, 1$
	ld	a, (LOOP_BANK)
	cp	#0xFF
	jr	z, gap
	ld	a, (TAIL)
	or	a
	jr	nz, 1$			; a short loop can turn again during the fade
	ld	a, (D_TAIL)
	ld	(TAIL), a
1$:
	ld	a, (LOOP_BANK)
	cp	#0xFF
	jp	z, stop
	ld	(BANK), a
	ld	(0xFFFF), a
	ld	a, (LOOPS)
	inc	a
	ld	(LOOPS), a
	ld	hl, (LOOP_PTR)
	jr	next
bank:
	ld	a, (BANK)
	inc	a
	ld	(BANK), a
	ld	(0xFFFF), a
	ld	hl, #0x8000
	jr	next
write:
	ld	c, a
	bit	4, a
	jr	nz, volume
	out	(0x7F), a
	rrca
	rrca
	rrca
	rrca
	and	#7			; the register
	cp	#6
	jr	z, noise
	ld	e, a			; a tone period: its data byte follows
	ld	d, #0
	ld	b, (hl)
	inc	hl
	ld	a, b
	out	(0x7F), a
	push	hl
	ld	hl, #PERIOD
	add	hl, de
	ld	a, b
	and	#0x0F
	rlca
	rlca
	rlca
	rlca
	ld	e, a
	ld	a, c
	and	#0x0F
	or	e
	ld	(hl), a
	inc	hl
	ld	a, b
	rrca
	rrca
	rrca
	rrca
	and	#0x03
	ld	(hl), a
	pop	hl
	jp	next
volume:
	rlca
	rlca
	rlca
	and	#3
	ld	e, a
	ld	d, #0
	push	hl
	ld	hl, #RAW
	add	hl, de
	ld	a, c
	and	#0x0F
	ld	(hl), a
	call	level
	pop	hl
	jp	next
; E: channel. Use the same saturated attenuation for the chip and the meters.
level:
	ld	hl, #FADE
	add	a, (hl)
	cp	#16
	jr	c, 1$
	ld	a, #15
1$:	ld	hl, #ATTEN
	add	hl, de
	ld	(hl), a
	ld	a, e
	rrca
	rrca
	rrca
	or	#0x90
	or	(hl)
	out	(0x7F), a
	ret
noise:
	ld	a, c
	and	#7
	ld	(NOISE), a
	jp	next

; The time and the loops since the song started.
clock:
	ld	a, (GAP)
	or	a
	ret	nz
	ld	a, (PLAYING)
	or	a
	ret	z
	ld	hl, #FCOUNT
	inc	(hl)
	ld	a, (hl)
	cp	#60
	ret	c
	ld	(hl), #0
	inc	hl
	inc	(hl)
	ld	a, (hl)
	cp	#60
	ret	c
	ld	(hl), #0
	inc	hl
	inc	(hl)
	ret

vdp:
	ld	a, e
	out	(0xBF), a
	ld	a, d
	out	(0xBF), a
	ret

; Prepare the browser outside VBlank. C is the palette attribute for the
; entire row, including spaces. The play mark is independent of the cursor.
song_name:
	call	entry
	ld	de, #6
	add	hl, de
	ld	e, (hl)
	inc	hl
	ld	d, (hl)
	ex	de, hl
	ret

browser:
	ld	hl, (NAME)
	ld	a, (PLAYING)
	or	a
	jr	nz, 1$
	ld	a, (CURSOR)		; preview the selected title when stopped
	call	song_name
1$:	ld	de, #BROWSER
	ld	bc, #60 * 256
	call	cells
	ld	a, (PLAYING)
	or	a
	jr	nz, 6$
	ld	hl, (D_STOP)
	ld	de, #BROWSER
	ld	b, #4
	call	cells
	ld	de, #BROWSER + 120
6$:
	ld	a, (FIRST)
	ld	(ROW_SONG), a
2$:	ld	a, (ROW_SONG)
	ld	hl, #D_COUNT
	cp	(hl)
	ret	nc			; rows past a short list stay blank
	ld	hl, #CURSOR
	cp	(hl)
	ld	c, #0
	jr	nz, 3$
	ld	c, #8
3$:	ld	hl, #CURRENT
	cp	(hl)
	jr	nz, 4$
	ld	a, (PLAYING)
	or	a
	jr	z, 4$
	ld	a, (D_ARROW)
	jr	5$
4$:	ld	a, (D_SPACE)
5$:	ld	(de), a
	inc	de
	ld	a, c
	ld	(de), a
	inc	de
	push	de
	ld	a, (ROW_SONG)
	call	song_name
	ld	de, #60			; after the banner comes the list label
	add	hl, de
	pop	de
	ld	b, #19
	call	cells
	ld	hl, #ROW_SONG
	inc	(hl)
	ld	a, (hl)
	ld	hl, #FIRST
	sub	(hl)
	cp	#ROWS
	jr	c, 2$
	ret

cells:
	ld	a, (hl)
	inc	hl
	ld	(de), a
	inc	de
	ld	a, c
	ld	(de), a
	inc	de
	djnz	cells
	ret

; E: channel. Return its note record number or zero for silence.
note:
	ld	hl, #ATTEN
	add	hl, de
	ld	a, (hl)
	cp	#15
	jr	nz, 1$
	xor	a
	ret
1$:	ld	a, e
	cp	#3
	jr	z, 2$
	ld	hl, #PERIOD
	add	hl, de
	add	hl, de
	ld	e, (hl)
	inc	hl
	ld	d, (hl)
	ld	hl, (D_PERIODS)
	jr	4$
2$:	ld	a, (NOISE)
	cp	#3
	jr	nz, 3$
	ld	hl, (D_PERIODS)
	ld	de, #1024		; periodic bass at square 3's rate / 16
	add	hl, de
	ld	de, (PERIOD + 4)
	jr	4$
3$:	ld	hl, (D_NOISE)
	ld	e, a
4$:	add	hl, de
	ld	a, (hl)
	ret

; Transpose the four columns into consecutive name table entries per row.
prepare:
	ld	ix, #BARS
	ld	iy, #LABELS
	xor	a
1$:	ld	e, a
	ld	d, #0
	ld	hl, #ATTEN
	add	hl, de
	rlca
	rlca
	rlca
	rlca
	or	(hl)
	ld	l, a
	ld	h, #0
	add	hl, hl
	add	hl, hl
	ld	bc, (D_METERS)
	add	hl, bc
	ld	a, (hl)
	ld	0(ix), a
	inc	hl
	ld	a, (hl)
	ld	8(ix), a
	inc	hl
	ld	a, (hl)
	ld	16(ix), a
	inc	hl
	ld	a, (hl)
	ld	24(ix), a
	inc	ix
	inc	ix
	push	de
	call	note
	pop	de
	ld	hl, #KEYS
	add	hl, de
	ld	(hl), a
	ld	l, a
	ld	h, #0
	add	hl, hl
	add	hl, hl
	add	hl, hl
	ld	bc, (D_RECORDS)
	add	hl, bc
	push	de
	push	iy
	pop	de
	ld	bc, #3 * 256
	call	cells
	push	de
	pop	iy
	pop	de
	ld	c, (hl)
	inc	hl
	ld	b, (hl)
	ld	hl, #SPR_Y
	add	hl, de
	ld	(hl), b
	ld	hl, #SPR_XT
	add	hl, de
	add	hl, de
	ld	(hl), c
	ld	a, e
	inc	a
	cp	#4
	jp	c, 1$

	; Give every sprite sharing a key the same striped pattern. Hidden
	; sprites have Y=0, outside the LCD, not the SAT terminator ($D0).
	ld	de, #SPR_XT + 1
	ld	ix, #KEYS
2$:	ld	hl, #KEYS + 3
	ld	b, #4
	ld	c, #0
3$:	ld	a, (hl)
	cp	0(ix)
	scf
	jr	z, 4$
	or	a
4$:	rl	c
	dec	hl
	djnz	3$
	ld	a, (D_MARKER)
	add	a, c
	ld	(de), a
	inc	de
	inc	de
	inc	ix
	ld	a, e
	cp	#< (SPR_XT + 9)
	jr	nz, 2$
	ret

; The browser is at most 440 bytes. OTIR keeps even a full page change
; within the blanking interval; the PSG stream is serviced every frame.
draw:
	ld	de, #0x7F00
	call	vdp
	ld	hl, #SPR_Y
	ld	bc, #0x05BE
	otir
	ld	de, #0x7F80
	call	vdp
	ld	b, #8
	otir
	ld	de, (D_BARS)
	ld	hl, #BARS
	ld	b, #4
1$:	push	bc
	call	vdp
	ld	b, #8
	otir
	call	next_row
	pop	bc
	djnz	1$
	ld	de, (D_LABELS)
	ld	b, #4
2$:	push	bc
	call	vdp
	ld	b, #6
	otir
	ld	a, e
	add	a, #10
	ld	e, a
	pop	bc
	djnz	2$
	ld	de, (D_TIME)
	call	vdp
	ld	a, (D_ZERO)
	ld	d, a
	ld	a, (MINUTES)
	call	two
	ld	a, (D_COLON)
	call	tile
	ld	a, (SECONDS)
	call	two
	ld	a, (LIST_DIRTY)
	or	a
	jr	z, 4$
	xor	a
	ld	(LIST_DIRTY), a
	ld	de, (D_BROWSER)
	ld	hl, #BROWSER
	ld	a, (D_COUNT)
	cp	#ROWS
	jr	c, 3$
	ld	a, #ROWS
3$:	add	a, #3
	ld	c, #0xBE
5$:	push	af
	call	vdp
	ld	b, #40
	otir
	call	next_row
	pop	af
	dec	a
	jr	nz, 5$
4$:	ld	de, (D_LOOPS)
	call	vdp
	ld	a, (D_BAND_ZERO)
	ld	d, a
	ld	a, (LOOPS)
	jr	two

next_row:
	ld	a, e
	add	a, #64
	ld	e, a
	ret	nc
	inc	d
	ret

two:
	ld	b, #0
1$:	cp	#100
	jr	c, 2$
	sub	#100
	jr	1$
2$:	cp	#10
	jr	c, 3$
	sub	#10
	inc	b
	jr	2$
3$:	ld	c, a
	ld	a, b
	call	digit
	ld	a, c
digit:
	add	a, d
tile:
	out	(0xBE), a
	xor	a
	out	(0xBE), a
	ret

; Mode 4, display off, no interrupts; name table $3800, sprites $3F00.
registers:
	.db	0x06, 0x80, 0xFF, 0xFF, 0xFF, 0xFF, 0xFB, 0x00, 0x00, 0x00, 0xFF

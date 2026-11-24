/* The songs on MSX-MUSIC and the PSG (music.c, docs/msx.md). */
#ifndef MUSIC_H
#define MUSIC_H

/* Find the FM unit (fm.s) and silence both chips; 0 when there is no MSX-MUSIC (the PSG still plays). */
unsigned char music_init(void);
/* Start song `song`, its volume rising from 0 over `frames` (0: at once). */
void music_play(unsigned char song, unsigned int frames);
/* Take the song's volume to `level` (0-128) over `frames`; stop it there when `stop`. */
void music_fade(unsigned char level, unsigned int frames, unsigned char stop);
/* Once a frame, from the frame interrupt. */
void music_frame(void);

extern unsigned char fm_kind, fm_slot;

#endif

/* The songs on MSX-MUSIC and the PSG (music.c, docs/msx.md). */
#ifndef MUSIC_H
#define MUSIC_H

/* Find the FM unit (fm.s) and silence both chips; 0 when there is no MSX-MUSIC (the PSG still plays). */
unsigned char music_init(void);
/* Start song `song`, its volume rising from 0 over `frames` (0: at once). */
void music_play(unsigned char song, unsigned int frames);
/* Take the song's volume to `level` (0-128) over `frames`; stop it there when `stop`. */
void music_fade(unsigned char level, unsigned int frames, unsigned char stop);
/* Start effect k (msx_sfx) on its layer; stop it. Taken by the next frame interrupt. */
void sound_play(unsigned char k);
void sound_stop(unsigned char k);
/* 1 while fewer than `frames` frames have passed since effect k started, unless another started on its layer
   since ($1046: its end or its next marker, gg_sfx.commands; the source's marker may come after its last sound). */
unsigned char sound_playing(unsigned char k, unsigned int frames);
/* Once a frame, from the frame interrupt. */
void music_frame(void);

extern unsigned char fm_kind, fm_slot;

#endif

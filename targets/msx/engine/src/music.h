/* The songs on MSX-MUSIC and the PSG (music.c, docs/msx.md). */
#ifndef MUSIC_H
#define MUSIC_H

/* Find the FM unit (fm.s) and silence both chips; 0 when there is no MSX-MUSIC (the PSG still plays). */
unsigned char music_init(void);
/* Start song `song`, its volume rising from 0 over `frames` (0: at once). */
void music_play(unsigned char song, unsigned int frames) __banked;
/* Change intro to theme at the next first + n*period (in sixteenths of a frame). */
void music_section(unsigned char song, unsigned int first, unsigned int period) __banked;
/* Take the song's volume to `level` (0-128) over `frames`; stop it there when `stop`. */
void music_fade(unsigned char level, unsigned int frames, unsigned char stop) __banked;
/* music_fade from `after` frames on (a request of music_play or music_fade before then replaces it). */
void music_fade_later(unsigned char level, unsigned int frames, unsigned char stop, unsigned int after) __banked;
#define SFX_QUEUE 8
/* Effect k (msx_sfx): 1 start it on its layer, 2 stop it, 3 start it from silence to full over `frames`, 4 take
   it to silence over `frames` and stop it ($1043 / $1044). Taken by the next frame interrupt. */
void sound_command(unsigned char command, unsigned char k, unsigned int frames) __banked;
#define sound_play(k) sound_command(1, (k), 0)
#define sound_stop(k) sound_command(2, (k), 0)
/* Replace a loop by its ending at point + n*period (sixteenths), or first (whole frames) on pass 1. */
void sound_switch(unsigned char loop, unsigned char ending, unsigned int period, unsigned int point,
                  unsigned int first) __banked;
/* 1 while fewer than `frames` frames have passed since effect k started, unless another started on its layer
   since ($1046: its end or its next marker, gg_sfx.commands; the source's marker may come after its last sound). */
unsigned char sound_playing(unsigned char k, unsigned int frames);
/* Frames since the last music_play (text.c's MUSIC_WAIT: a song's marker). */
extern volatile unsigned int music_elapsed;
/* Once a frame, from the frame interrupt. */
void music_frame(void);

extern unsigned char fm_kind, fm_slot;

#endif

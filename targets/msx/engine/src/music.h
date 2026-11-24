/* The songs through MSX-MIDI (music.c, docs/msx.md). */
#ifndef MUSIC_H
#define MUSIC_H

void music_init(void);
/* Start song `song`, its volume rising from 0 over `frames` (0: at once). */
void music_play(unsigned char song, unsigned int frames);
/* Take the song's volume to `level` (0-128) over `frames`; stop it there when `stop`. */
void music_fade(unsigned char level, unsigned int frames, unsigned char stop);
/* Once a frame, from the frame interrupt. */
void music_frame(void);
/* Send what the queue holds while the 8251 takes it (call while waiting). */
void music_pump(void);

#endif

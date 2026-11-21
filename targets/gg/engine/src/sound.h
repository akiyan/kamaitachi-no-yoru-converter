/* Game Gear runtime: music (music.s, sound.c). */
#ifndef SOUND_H
#define SOUND_H

void music_frame(void);         /* music.s, from the frame interrupt */
void music_play(unsigned char song, unsigned int fade_in);
void music_fade(unsigned char target, unsigned int frames, unsigned char stop);
void music_stop(void);

extern unsigned char music_wait;

#endif

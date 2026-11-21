/* Game Gear runtime: music and sound effects (psg.s plays them, sound.c starts and stops them). */
#ifndef SOUND_H
#define SOUND_H

void sound_frame(void);         /* psg.s, from the frame interrupt */
void music_play(unsigned char song, unsigned int fade_in);
void music_fade(unsigned char target, unsigned int frames, unsigned char stop);
void music_stop(void);
void sound_play(unsigned char effect);
void sound_stop(unsigned char effect);
unsigned char sound_playing(unsigned char effect, unsigned int frames);

#endif

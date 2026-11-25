/* Game Gear runtime: music and sound effects (psg.s plays them, sound.c starts and stops them). */
#ifndef SOUND_H
#define SOUND_H

typedef struct {
    unsigned char bank;
    unsigned int address;
    unsigned char loop_bank;
    unsigned int loop;             /* PCM: sample count */
    unsigned char mask;             /* channels; 0x80: PCM; 0x40: a loop on layer 2 */
} Effect;
extern const Effect sound_effects[]; /* slot 1 must map bank 1 */

void sound_frame(void);         /* psg.s, from the frame interrupt */
void music_play(unsigned char song, unsigned int fade_in);
void music_fade(unsigned char target, unsigned int frames, unsigned char stop);
void music_stop(void);
void sound_play(unsigned char effect);
void sound_stop(unsigned char effect);
unsigned char sound_playing(unsigned char effect, unsigned int frames);
void sound_switch(const unsigned char *args);   /* sound_data.c (bank 1: map it into slot 1 first) */
void music_section(const unsigned char *args);  /* sound_data.c (bank 1: map it into slot 1 first) */
void sound_tasks(void);         /* sound_data.c (bank 1), from the text's frame while a switch or section waits */
extern unsigned char switch_loop, section_song;

#endif

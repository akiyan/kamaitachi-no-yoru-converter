/* Schedule the text's requests in the second code bank. The frame interrupt in bank 0 (music.c)
   takes them from RAM; it need not compute the next turn of a song or an effect itself. */
#include "music.h"

extern volatile unsigned char music_request, sfx_head, sfx_tail;
extern unsigned char request_song, request_level, request_stop, section_song;
extern unsigned int request_frames, request_after;
extern volatile unsigned int section_left, switch_left;
extern unsigned char switch_layer, switch_loop, switch_ending;
extern unsigned char sfx_command[], sfx_arg[], layer_mask[], fx_number[];
extern unsigned int sfx_frames[], fx_elapsed[];

/* First point + n*period not before elapsed, in sixteenths of a frame. Return the wait in whole
   frames, rounded up, plus one (0 means no request). Step by powers of two to bound the work with
   interrupts off even after a long wait. Bank 1 cannot call SDCC's division routine in bank 0. */
static unsigned int next_turn(unsigned int elapsed, unsigned int point, unsigned int period)
{
    unsigned long now = (unsigned long)elapsed << 4, at = point, stride = period;
    if (at < now) {
        while (at + stride < now)
            stride <<= 1;
        while (stride > period) {
            stride >>= 1;
            if (at + stride < now)
                at += stride;
        }
        at += period;
    }
    return 1 + (unsigned int)((at - now + 15) >> 4);
}

void sound_command(unsigned char command, unsigned char k, unsigned int frames) __banked
{
    unsigned char next = (sfx_head + 1) & (SFX_QUEUE - 1);
    if (next == sfx_tail)
        return;
    sfx_command[sfx_head] = command;
    sfx_arg[sfx_head] = k;
    sfx_frames[sfx_head] = frames ? frames : 1;
    sfx_head = next;
}

void sound_switch(unsigned char loop, unsigned char ending, unsigned int period, unsigned int point,
                  unsigned int first) __banked
{
    unsigned char layer;
    unsigned int elapsed;
    __asm__("di");
    layer = fx_number[1] == loop && layer_mask[1] ? 1 : 2;
    elapsed = fx_elapsed[layer];
    switch_layer = layer;
    switch_loop = loop;
    switch_ending = ending;
    if (!period || fx_number[layer] != loop || !layer_mask[layer])
        switch_left = 1;
    else if (first && elapsed <= (point >> 4))
        switch_left = first > elapsed ? first - elapsed + 1 : 1;
    else
        switch_left = next_turn(elapsed, point, period);
    __asm__("ei");
}

void music_section(unsigned char song, unsigned int first, unsigned int period) __banked
{
    __asm__("di");
    section_song = song;
    section_left = next_turn(music_elapsed, first, period);
    __asm__("ei");
}

void music_play(unsigned char song, unsigned int frames) __banked
{
    __asm__("di");
    section_left = 0;
    music_elapsed = 0;
    request_song = song;
    request_frames = frames;
    request_after = 0;
    music_request = 1;
    __asm__("ei");
}

void music_fade_later(unsigned char level, unsigned int frames, unsigned char stop, unsigned int after) __banked
{
    __asm__("di");
    if (stop) section_left = 0;
    request_level = level;
    request_frames = frames;
    request_stop = stop;
    request_after = after;
    music_request = 2;
    __asm__("ei");
}

void music_fade(unsigned char level, unsigned int frames, unsigned char stop) __banked
{
    music_fade_later(level, frames, stop, 0);
}

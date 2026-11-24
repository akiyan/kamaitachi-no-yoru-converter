/* MSX runtime: the songs through the turbo R GT's MSX-MIDI (docs/msx.md).
 *
 * converter/msx/msx_music.py gives every song as groups of MIDI bytes, one group per frame
 * that has events. The frame interrupt (music_frame) moves the due groups into a queue and
 * handles the song commands; the main loop sends the queue to the 8251 (port $E8) whenever
 * it waits (music_pump), at 31250 bit/s from the 8253's counter 0 (4 MHz / 8, x16).
 * The volume is the GM master volume (F0 7F 7F 04 01 ll mm F7), sent when it changes; a new
 * song or a stop first sends All Sound Off and Reset All Controllers on all 16 channels. */
#include "layout.h"
#include "bank.h"
#include "music.h"

__sfr __at 0xE8 MIDI_DATA;
__sfr __at 0xE9 MIDI_COMMAND;
__sfr __at 0xEC TIMER0;
__sfr __at 0xEF TIMER_CONTROL;

#define DATA_WINDOW 0x8000U
#define BANK_END 0xC000U
#define QUEUE 2048U
#define NEXT_BANK 0xFE
#define LOOP 0xFF
#define FULL 128

struct song { unsigned char bank; unsigned int address; };
static const struct song songs[MUSIC_COUNT] = MUSIC_SONGS;

static unsigned char queue[QUEUE];
static volatile unsigned int head, tail;

/* requests from the main loop, taken by the next frame interrupt */
static volatile unsigned char request;          /* 1 play, 2 fade */
static unsigned char request_song, request_level, request_stop;
static unsigned int request_frames;

static unsigned char playing, song_bank, wait_frames;
static const unsigned char *pos;
static unsigned char song_number;
static unsigned int level;                       /* 8.8 */
static int step;                                 /* 8.8 per frame */
static unsigned int fade_left;
static unsigned char target, stop_after, sent_level = 0xFF;

void music_init(void)
{
    unsigned char k;
    TIMER_CONTROL = 0x36;           /* counter 0, mode 3 */
    TIMER0 = 8;
    TIMER0 = 0;
    for (k = 0; k < 3; k++)
        MIDI_COMMAND = 0;           /* 8251 reset: three 0s, then the internal reset */
    MIDI_COMMAND = 0x40;
    MIDI_COMMAND = 0x4E;            /* mode: x16, 8 bits, no parity, 1 stop bit */
    MIDI_COMMAND = 0x01;            /* command: transmit only. DTR (bit 1) would enable the 8253's timer
                                       interrupt and RTS (bit 5) the receive one (MSX-MIDI) */
}

static void put(unsigned char b)
{
    unsigned int next = (head + 1) & (QUEUE - 1);
    if (next == tail)
        return;                     /* full: drop (the queue holds about 40 frames of a busy song) */
    queue[head] = b;
    head = next;
}

void music_pump(void)
{
    for (;;) {
        unsigned int h;
        __asm__("di");
        h = head;
        __asm__("ei");
        if (tail == h || !(MIDI_COMMAND & 0x01))
            return;
        MIDI_DATA = queue[tail];
        tail = (tail + 1) & (QUEUE - 1);
    }
}

static void silence(void)
{
    unsigned char ch;
    for (ch = 0; ch < 16; ch++) {
        put(0xB0 | ch); put(120); put(0);       /* All Sound Off */
        put(121); put(0);                       /* Reset All Controllers (running status) */
    }
}

static void master_volume(void)
{
    unsigned char v = level >> 8;
    if (v > 127)
        v = 127;
    if (v == sent_level)
        return;
    sent_level = v;
    put(0xF0); put(0x7F); put(0x7F); put(0x04); put(0x01); put(0); put(v); put(0xF7);
}

static unsigned char next_byte(void)
{
    unsigned char b = *pos++;
    return b;
}

/* Read the next group's wait, past bank ends and the song's loop. */
static void next_wait(void)
{
    for (;;) {
        unsigned char w = *pos;
        if (w == NEXT_BANK) {
            data_bank(++song_bank);
            pos = (const unsigned char *)DATA_WINDOW;
        } else if (w == LOOP) {
            song_bank = MUSIC_BANK + songs[song_number].bank;
            data_bank(song_bank);
            pos = (const unsigned char *)songs[song_number].address;
        } else {
            wait_frames = w;
            pos++;
            return;
        }
    }
}

static void start_fade(unsigned char to, unsigned int frames)
{
    target = to;
    if (!frames) {
        level = (unsigned int)to << 8;
        fade_left = 0;
        return;
    }
    step = (int)(((long)to * 256 - (long)level) / (long)frames);
    fade_left = frames;
}

void music_frame(void)
{
    unsigned char before = data_bank_now;
    if (request == 1) {
        silence();
        song_number = request_song;
        song_bank = MUSIC_BANK + songs[song_number].bank;
        data_bank(song_bank);
        pos = (const unsigned char *)songs[song_number].address;
        playing = 1;
        stop_after = 0;
        level = request_frames ? 0 : FULL << 8;
        sent_level = 0xFF;
        start_fade(FULL, request_frames);
        next_wait();
    } else if (request == 2) {
        stop_after = request_stop;
        start_fade(request_level, request_frames);
        if (!request_frames && stop_after && playing) {
            playing = 0;
            silence();
        }
    }
    request = 0;
    if (fade_left) {
        level += step;
        if (!--fade_left) {
            level = (unsigned int)target << 8;
            if (stop_after && playing) {
                playing = 0;
                silence();
            }
        }
    }
    if (playing) {
        master_volume();
        data_bank(song_bank);
        while (playing && !wait_frames) {
            unsigned char count = next_byte();
            while (count--)
                put(next_byte());
            next_wait();
        }
        if (wait_frames)
            wait_frames--;
    }
    data_bank(before);
}

void music_play(unsigned char song, unsigned int frames)
{
    __asm__("di");
    request_song = song;
    request_frames = frames;
    request = 1;
    __asm__("ei");
}

void music_fade(unsigned char level_, unsigned int frames, unsigned char stop)
{
    __asm__("di");
    request_level = level_;
    request_frames = frames;
    request_stop = stop;
    request = 2;
    __asm__("ei");
}

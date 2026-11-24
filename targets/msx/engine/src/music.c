/* MSX runtime: the songs on MSX-MUSIC (YM2413, OPLL) and the PSG (AY-3-8910) (docs/msx.md).
 *
 * converter/msx/msx_music.py gives every song as groups of register writes, one group per frame
 * that changes something. The frame interrupt (music_frame) plays the due group and the song
 * commands. The volume registers (OPLL $30-$38, PSG 8-10) are kept as the song wrote them and
 * written lowered by MUSIC_ATTEN[level] steps of 3 dB, again whenever the level changes (fades).
 * A new song or a stop first keys every OPLL channel and drum off and silences the PSG.
 * Without MSX-MUSIC (fm_kind 0) the OPLL writes go nowhere and the PSG parts still play. */
#include "layout.h"
#include "bank.h"
#include "music.h"

__sfr __at 0xA0 PSG_ADDRESS;
__sfr __at 0xA1 PSG_DATA;

#define DATA_WINDOW 0x8000U
#define PSG 0x40
#define WAIT 0x80
#define NEXT_BANK 0xFE
#define LOOP 0xFF
#define FULL 128

/* fm.s */
unsigned char fm_find(void);
void opll_write(void);
extern unsigned char opll_reg, opll_value;

struct song { unsigned char bank; unsigned int address; };
static const struct song songs[MUSIC_COUNT] = MUSIC_SONGS;
static const unsigned char atten[129] = MUSIC_ATTEN;

/* requests from the main loop, taken by the next frame interrupt */
static volatile unsigned char request;          /* 1 play, 2 fade */
static unsigned char request_song, request_level, request_stop;
static unsigned int request_frames;

static unsigned char playing, song_bank, wait_frames, song_number;
static const unsigned char *pos;
static unsigned int level;                       /* 8.8 */
static int step;                                 /* 8.8 per frame */
static unsigned int fade_left;
static unsigned char target, stop_after, offset;

static unsigned char opll_volume[9];             /* $30-$38 as the song wrote them */
static unsigned char rhythm;                     /* $0E as written */
static unsigned char psg_volume[3];

static void opll(unsigned char reg, unsigned char value)
{
    opll_reg = reg;
    opll_value = value;
    opll_write();
}

static void psg(unsigned char reg, unsigned char value)
{
    PSG_ADDRESS = reg;
    PSG_DATA = value;
}

static unsigned char lower(unsigned char vol)    /* a 4-bit attenuation, `offset` steps more */
{
    unsigned char v = vol + offset;
    return v > 15 ? 15 : v;
}

static void write_opll_volume(unsigned char k)
{
    unsigned char v = opll_volume[k];
    if (k >= 7 && (rhythm & 0x20))               /* rhythm: $37 HH|SD, $38 TOM|CYM: both nibbles */
        opll(0x30 + k, lower(v >> 4) << 4 | lower(v & 15));
    else
        opll(0x30 + k, (v & 0xF0) | lower(v & 15));
}

static void write_psg_volume(unsigned char k)
{
    unsigned char v = psg_volume[k], a = v & 15;
    psg(8 + k, (v & 0x10) | (a > offset ? a - offset : 0));
}

static void write_volumes(void)
{
    unsigned char k;
    for (k = 0; k < 9; k++)
        write_opll_volume(k);
    for (k = 0; k < 3; k++)
        write_psg_volume(k);
}

static void silence(void)
{
    unsigned char k;
    for (k = 0; k < 9; k++)
        opll(0x20 + k, 0);
    opll(0x0E, 0);
    rhythm = 0;
    for (k = 0; k < 3; k++) {
        psg_volume[k] = 0;
        psg(8 + k, 0);
    }
}

unsigned char music_init(void)
{
    fm_find();
    silence();
    psg(7, 0xB8);                               /* tones off the noise; MSX: port B out, port A in */
    return fm_kind;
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

/* Read the next group's writes, past bank ends and the song's loop, up to its wait. */
static void play_group(void)
{
    for (;;) {
        unsigned char b = *pos++;
        if (b < PSG) {
            unsigned char v = *pos++;
            if (b >= 0x30 && b <= 0x38) {
                opll_volume[b - 0x30] = v;
                write_opll_volume(b - 0x30);
            } else {
                if (b == 0x0E)
                    rhythm = v;
                opll(b, v);
            }
        } else if (b < WAIT) {
            unsigned char v = *pos++;
            b -= PSG;
            if (b >= 8 && b <= 10) {
                psg_volume[b - 8] = v;
                write_psg_volume(b - 8);
            } else
                psg(b, b == 7 ? (v & 0x3F) | 0x80 : v);   /* keep the MSX's port directions */
        } else if (b == NEXT_BANK) {
            data_bank(++song_bank);
            pos = (const unsigned char *)DATA_WINDOW;
        } else if (b == LOOP) {
            song_bank = MUSIC_BANK + songs[song_number].bank;
            data_bank(song_bank);
            pos = (const unsigned char *)songs[song_number].address;
        } else {
            wait_frames = b - WAIT;
            return;
        }
    }
}

void music_frame(void)
{
    unsigned char before = data_bank_now, old_offset = offset;
    if (request == 1) {
        silence();
        song_number = request_song;
        song_bank = MUSIC_BANK + songs[song_number].bank;
        pos = (const unsigned char *)songs[song_number].address;
        playing = 1;
        stop_after = 0;
        wait_frames = 0;
        level = request_frames ? 0 : FULL << 8;
        start_fade(FULL, request_frames);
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
    offset = atten[(level >> 8) > FULL ? FULL : level >> 8];
    if (playing) {
        if (offset != old_offset)
            write_volumes();
        if (!wait_frames) {
            data_bank(song_bank);
            play_group();
        }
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

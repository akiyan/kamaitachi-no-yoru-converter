/* MSX runtime: the songs on MSX-MUSIC (YM2413, OPLL) and the PSG (AY-3-8910) (docs/msx.md).
 *
 * converter/msx/msx_music.py gives every song as groups of register writes, one group per frame
 * that changes something. The frame interrupt (music_frame) plays the due group and the song
 * commands. The volume registers (OPLL $30-$38, PSG 8-10) are kept as the song wrote them and
 * written lowered by MUSIC_ATTEN[level] steps of 3 dB, again whenever the level changes (fades).
 * A new song or a stop first keys every OPLL channel and drum off, at the quietest volume, and silences
 * the PSG.
 * Without MSX-MUSIC (fm_kind 0) the OPLL writes go nowhere and the PSG parts still play.
 *
 * The sound effects (converter/msx/msx_sfx.py) play on the PSG too, in two layers beside the song: a
 * looping effect and a one-shot. Each layer keeps the AY registers it wrote; every frame psg_update()
 * gives each channel to the one-shot when it uses the channel, else to the looping effect, else to the
 * song, and writes what changed (the mixer's bits per channel, the noise period of the highest layer
 * whose noise sounds, the volumes lowered by the song's fade or the effect's). An effect can fade in from
 * silence or out to it and stop ($1043 / $1044, as the source's scalar: MUSIC_ATTEN of a level 0-128). */
#include "layout.h"
#include "bank.h"
#include "music.h"

__sfr __at 0xA0 PSG_ADDRESS;
__sfr __at 0xA1 PSG_DATA;

#define DATA_WINDOW 0x8000U
#define PSG 0x40
#define WAIT 0x80
#define REPEAT 0xFD              /* the group at the offset that follows, then on from here */
#define NEXT_BANK 0xFE
#define LOOP 0xFF
#define SFX_LOOP 0xFD
#define FULL 128

/* fm.s */
unsigned char fm_find(void);
void opll_write(void);
extern unsigned char opll_reg, opll_value;

struct song { unsigned char bank; unsigned int address; unsigned char atten; };   /* atten: the song's steps */
static const struct song songs[MUSIC_COUNT] = MUSIC_SONGS;
static const unsigned char atten[129] = MUSIC_ATTEN;

/* requests from the main loop, taken by the next frame interrupt */
static volatile unsigned char request;          /* 1 play, 2 fade */
static unsigned char request_song, request_level, request_stop;
static unsigned int request_frames;
static unsigned int request_after;              /* frame interrupts before a fade request is taken */

volatile unsigned int music_elapsed;
static unsigned char playing, song_bank, wait_frames, song_number;
static const unsigned char *pos;
static const unsigned char *resume;      /* where a REPEAT came from: the group after it */
static unsigned int level;                       /* 8.8 */
static int step;                                 /* 8.8 per frame */
static unsigned int fade_left;
static unsigned char target, stop_after, offset;

static unsigned char opll_volume[9];             /* $30-$38 as the song wrote them */
static unsigned char rhythm;                     /* $0E as written */

/* PSG layers: 0 the song, 1 a looping effect, 2 a one-shot effect */
#define LAYERS 3
static unsigned char layer_reg[LAYERS][11];      /* AY registers 0-10 as each layer wrote them */
static unsigned char layer_mask[LAYERS] = {7, 0, 0};   /* the channels a playing layer uses */
static unsigned char ay[11];                     /* as written to the AY */
static unsigned char ay_written;

struct effect { unsigned char bank; unsigned int address; unsigned char loop_bank; unsigned int loop_address;
                unsigned char channels; };
static const struct effect effects[SFX_COUNT] = SFX_SOUNDS;
static unsigned char fx_number[LAYERS], fx_bank[LAYERS], fx_wait[LAYERS];
/* frames since the layer's last effect started, on after it ends (a wait lasts to the source's marker, which
   may come after the last sound); none started: 0xFFFF */
static unsigned int fx_elapsed[LAYERS] = {0xFFFF, 0xFFFF, 0xFFFF};
static const unsigned char *fx_pos[LAYERS];
static unsigned int fx_level[LAYERS], fx_fade[LAYERS];  /* 8.8 of 0-128; frames of its fade left */
static int fx_step[LAYERS];
static unsigned char fx_atten[LAYERS], fx_stop_after[LAYERS];

#define SFX_QUEUE 8
static volatile unsigned char sfx_head, sfx_tail;
static unsigned char sfx_command[SFX_QUEUE], sfx_arg[SFX_QUEUE];   /* 1 start, 2 stop, 3 fade in, 4 fade out */
static unsigned int sfx_frames[SFX_QUEUE];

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

static void write_volumes(void)
{
    unsigned char k;
    for (k = 0; k < 9; k++)
        write_opll_volume(k);
}

static void ay_set(unsigned char reg, unsigned char value)
{
    if (ay_written && ay[reg] == value)
        return;
    ay[reg] = value;
    psg(reg, value);
}

/* Each channel from its layer; the mixer and the noise period to match. Register 7 of every layer is
   the AY's: a clear bit turns a channel's tone (bits 0-2) or noise (bits 3-5) on. */
static void psg_update(void)
{
    unsigned char c, mixer = 0xBF, noise_layer = 0;     /* all off; MSX: port B out, port A in */
    for (c = 0; c < 3; c++) {
        unsigned char owner = (layer_mask[2] >> c) & 1 ? 2 : (layer_mask[1] >> c) & 1 ? 1 : 0;
        unsigned char *r = layer_reg[owner], v = r[8 + c];
        unsigned char bits = (1 << c) | (8 << c);
        {
            unsigned char a = v & 15, lower_by = owner ? fx_atten[owner] : offset;
            v = (v & 0x10) | (a > lower_by ? a - lower_by : 0);
        }
        ay_set(2 * c, r[2 * c]);
        ay_set(2 * c + 1, r[2 * c + 1]);
        ay_set(8 + c, v);
        mixer &= ~(~r[7] & bits);
        if (!(r[7] & (8 << c)) && owner >= noise_layer)
            noise_layer = owner;
    }
    ay_set(6, layer_reg[noise_layer][6]);
    ay_set(7, mixer);
    ay_written = 1;
}

/* Every channel and drum off, and their volumes at the quietest: a released note still sounds as it
   fades, and the volumes the stopped song left (kept unlowered for fades) would bring it back when the
   next song's level or a fade writes them (2026-11-25: a short sound at a song's start after a fade-out).
   A song writes a channel's volume before it plays there. */
static void silence(void)
{
    unsigned char k;
    for (k = 0; k < 9; k++) {
        opll(0x20 + k, 0);
        opll_volume[k] |= k >= 7 ? 0xFF : 0x0F;         /* $37/$38: both nibbles are drum volumes */
        opll(0x30 + k, opll_volume[k]);
    }
    opll(0x0E, 0);
    rhythm = 0;
    for (k = 0; k < 3; k++)
        layer_reg[0][8 + k] = 0;
    layer_reg[0][7] = 0x3F;                     /* the song's tones and noise off */
}

unsigned char music_init(void)
{
    fm_find();
    silence();
    psg_update();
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
            if (b <= 10)
                layer_reg[0][b] = v;                /* the song's PSG layer (psg_update writes it) */
        } else if (b == REPEAT) {
            /* The same writes as a group already in this bank (msx_music.pack): play those and come
               back here. A referenced group is never itself a reference, so one pointer is enough. */
            resume = pos + 2;
            pos = (const unsigned char *)(DATA_WINDOW + ((unsigned int)pos[0] | ((unsigned int)pos[1] << 8)));
        } else if (b == NEXT_BANK) {
            data_bank(++song_bank);
            pos = (const unsigned char *)DATA_WINDOW;
        } else if (b == LOOP) {
            song_bank = MUSIC_BANK + songs[song_number].bank;
            data_bank(song_bank);
            pos = (const unsigned char *)songs[song_number].address;
            resume = 0;
        } else {
            wait_frames = b - WAIT;
            if (resume) {
                pos = resume;
                resume = 0;
            }
            return;
        }
    }
}

static void fx_start(unsigned char layer, unsigned char k)
{
    fx_number[layer] = k;
    fx_bank[layer] = SFX_BANK + effects[k].bank;
    fx_pos[layer] = (const unsigned char *)effects[k].address;
    fx_wait[layer] = 0;
    fx_elapsed[layer] = 0;
    fx_level[layer] = FULL << 8;
    fx_fade[layer] = 0;
    fx_atten[layer] = 0;
    layer_mask[layer] = effects[k].channels;
    layer_reg[layer][7] = 0x3F;                 /* nothing on until the effect says */
}

static void fx_stop(unsigned char layer)
{
    layer_mask[layer] = 0;
}

/* One frame of an effect layer: its due group (msx_sfx's stream). */
static void fx_frame(unsigned char layer)
{
    if (fx_elapsed[layer] != 0xFFFF)
        fx_elapsed[layer]++;
    if (!layer_mask[layer])
        return;
    if (fx_fade[layer]) {
        fx_level[layer] += fx_step[layer];
        if (!--fx_fade[layer] && fx_stop_after[layer]) {
            fx_stop(layer);
            return;
        }
        fx_atten[layer] = atten[fx_level[layer] >> 8 > FULL ? FULL : fx_level[layer] >> 8];
    }
    if (fx_wait[layer]) {
        fx_wait[layer]--;
        return;
    }
    data_bank(fx_bank[layer]);
    for (;;) {
        unsigned char b = *fx_pos[layer]++;
        if (b < WAIT) {
            unsigned char v = *fx_pos[layer]++;
            if (b - PSG <= 10)
                layer_reg[layer][b - PSG] = v;
        } else if (b == NEXT_BANK) {
            data_bank(++fx_bank[layer]);
            fx_pos[layer] = (const unsigned char *)DATA_WINDOW;
        } else if (b == SFX_LOOP) {
            const struct effect *e = &effects[fx_number[layer]];
            fx_bank[layer] = SFX_BANK + e->loop_bank - 1;
            data_bank(fx_bank[layer]);
            fx_pos[layer] = (const unsigned char *)e->loop_address;
        } else if (b == LOOP) {
            fx_stop(layer);                     /* a one-shot ends: its channels go back */
            return;
        } else {
            fx_wait[layer] = b - WAIT - 1;
            return;
        }
    }
}

static void sfx_commands(void)
{
    while (sfx_tail != sfx_head) {
        unsigned char command = sfx_command[sfx_tail], k = sfx_arg[sfx_tail], layer;
        unsigned int frames = sfx_frames[sfx_tail];
        sfx_tail = (sfx_tail + 1) & (SFX_QUEUE - 1);
        if (command & 1) {                      /* a start, from silence if it fades in */
            layer = effects[k].loop_bank ? 1 : 2;
            fx_start(layer, k);
            if (command == 3) {
                fx_level[layer] = 0;
                fx_atten[layer] = atten[0];
                fx_step[layer] = (FULL << 8) / frames;
                fx_fade[layer] = frames;
                fx_stop_after[layer] = 0;
            }
        } else
            for (layer = 1; layer < LAYERS; layer++)
                if (layer_mask[layer] && fx_number[layer] == k) {
                    if (command == 2)
                        fx_stop(layer);
                    else {                      /* to silence, then stop */
                        fx_step[layer] = -(int)(fx_level[layer] / frames);
                        fx_fade[layer] = frames;
                        fx_stop_after[layer] = 1;
                    }
                }
    }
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

unsigned char sound_playing(unsigned char k, unsigned int frames)
{
    unsigned char layer = effects[k].loop_bank ? 1 : 2, playing;
    __asm__("di");
    playing = sfx_head != sfx_tail          /* a start the frame interrupt has not taken yet */
              || (fx_number[layer] == k && fx_elapsed[layer] < frames);
    __asm__("ei");
    return playing;
}

void music_frame(void)
{
    unsigned int before = data_bank_now;
    music_elapsed++;
    unsigned char old_offset = offset;
    unsigned char waiting = request == 2 && request_after;     /* a later fade: not yet */
    if (waiting) {
        request_after--;
    } else if (request == 1) {
        silence();
        song_number = request_song;
        song_bank = MUSIC_BANK + songs[song_number].bank;
        pos = (const unsigned char *)songs[song_number].address;
        resume = 0;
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
    if (!waiting)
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
    offset = atten[(level >> 8) > FULL ? FULL : level >> 8] + songs[song_number].atten;
    if (offset > 15)
        offset = 15;
    if (playing) {
        if (offset != old_offset)
            write_volumes();
        if (!wait_frames) {
            data_bank(song_bank);
            play_group();
        }
        wait_frames--;
    }
    sfx_commands();
    fx_frame(1);
    fx_frame(2);
    psg_update();
    data_bank(before);
}

void music_play(unsigned char song, unsigned int frames) __banked
{
    __asm__("di");
    music_elapsed = 0;
    request_song = song;
    request_frames = frames;
    request_after = 0;
    request = 1;
    __asm__("ei");
}

void music_fade(unsigned char level_, unsigned int frames, unsigned char stop) __banked
{
    __asm__("di");
    request_level = level_;
    request_frames = frames;
    request_stop = stop;
    request_after = 0;
    request = 2;
    __asm__("ei");
}

void music_fade_later(unsigned char level_, unsigned int frames, unsigned char stop, unsigned int after) __banked
{
    music_fade(level_, frames, stop);
    __asm__("di");
    request_after = after;
    __asm__("ei");
}

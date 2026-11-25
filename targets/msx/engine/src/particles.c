/* MSX runtime: the snow the guest room's curtains ($30) blow in through the window
 * (converter/msx/msx_particles.py, docs/msx.md): PARTICLES 8x8 sprites moved by the source's rules, drawn
 * in the picture's entry 12 (the room keeps it for the snow's colour, so they fade with the picture).
 * scene.c starts them with the curtains, moves them a frame (scene_frame; particles_s.s) and stops them
 * with the curtains. RAM code (msx_rom.RAM_C_SOURCES). */
#include "layout.h"
#include "bank.h"
#include "vdp.h"
#include "particles.h"

#define DATA_WINDOW 0x8000U
#define PATTERNS_VRAM 0x7800UL       /* R#6, as the snow's */
#define COLOURS_VRAM 0x7400UL
#define ENTRY 12

extern volatile unsigned int frames;

struct particle {                       /* particles_s.s reads it */
    unsigned char x, y;                 /* in the source's pixels */
    unsigned int at;                    /* the next word of its motion list */
    unsigned char tile;
};

static unsigned char on;
struct particle particle[PARTICLES];
unsigned char particle_count = PARTICLES;
const unsigned int *particle_words, *particle_starts, *particle_masks;
unsigned int particle_seed = 0xACE1;
void particles_move(void);              /* particles_s.s: a frame, the data window on PARTICLES_BANK */

static unsigned int random16(void)
{
    particle_seed ^= particle_seed << 7;
    particle_seed ^= particle_seed >> 9;
    particle_seed ^= particle_seed << 8;
    return particle_seed;
}

/* A free spot of the window, the tile by the frame count ($03:D5C4; particles_s.s's spawn the same). */
static void spawn(struct particle *p)
{
    unsigned int r;
    do
        r = random16() & 0x0FFF;
    while (r >= 0x0C00 || (particle_masks[r >> 4] & (0x8000U >> (r & 15))));
    p->x = (r & 0x3F) + 0x80;
    p->y = ((r >> 6) & 0x3F) + 0x70;
    p->tile = ((unsigned char)frames & 0x0E) >> 1;
}

void particles_start(void) __banked
{
    unsigned int before = data_bank_now;
    unsigned char k, colours[8];
    data_bank(PARTICLES_BANK);
    particle_masks = (const unsigned int *)(DATA_WINDOW + PARTICLE_MASKS_AT);
    particle_starts = (const unsigned int *)(DATA_WINDOW + PARTICLE_STARTS_AT);
    particle_words = (const unsigned int *)(DATA_WINDOW + PARTICLE_WORDS_AT);
    vdp_write(PATTERNS_VRAM, (const unsigned char *)DATA_WINDOW, 8 * 8);
    for (k = 0; k < 8; k++)
        colours[k] = ENTRY;
    for (k = 0; k < PARTICLES; k++) {
        vdp_write(COLOURS_VRAM + 16U * k, colours, 8);
        spawn(particle + k);
        particle[k].at = particle_starts[1] - 1;    /* list 0's end: the first move picks a list */
    }
    data_bank(before);
    on = 1;
    vdp_reg(1, 0x60);                   /* display, frame interrupt, 8x8 sprites */
    vdp_reg(8, 0x08);                   /* sprites on */
}

void particles_frame(void) __banked
{
    unsigned int before = data_bank_now;
    if (!on)
        return;
    data_bank(PARTICLES_BANK);
    particles_move();
    data_bank(before);
}

void particles_stop(void) __banked
{
    if (!on)
        return;
    on = 0;
    vdp_reg(8, 0x0A);                   /* sprites off */
    vdp_reg(1, 0x62);
}

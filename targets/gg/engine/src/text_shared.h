/* Game Gear runtime: text.c's state that text_bank.c (bank 1) uses too. */
#ifndef TEXT_SHARED_H
#define TEXT_SHARED_H

#define COLUMNS 20
#define ROWS 18
#define CELLS (ROWS * COLUMNS)
#define HEIGHT 144
#define SLOT1 (*(volatile unsigned char *)0xFFFE)
#define IS_SET(bits, cell) ((bits)[(cell) >> 3] & bit_of[(cell) & 7])

extern unsigned char ink[HEIGHT][COLUMNS], inked[CELLS / 8], stale[CELLS / 8];
extern unsigned int text_stale, stale_next, credits_begin;
extern volatile unsigned int vblank_count;
extern unsigned char credits_next, credits_page;
extern const unsigned char row_of[CELLS], bit_of[8], nearest[32], text_colors[6];
extern unsigned char pic_cram[64], pic_levels[96], cram_buffer[64], black, text_dark, cram_due;

/* text_bank.c (bank 1: map it into slot 1 first; they map nothing there). */
void credits_frame(void);
unsigned int dissolve_step(unsigned char step);
void fade_colors_banked(unsigned int loss);
void noise_frame(unsigned char step);
void morph_colors(unsigned char morph);

#endif

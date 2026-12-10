/* V9958 access for SCREEN5 (GRAPHIC 4): 256x212, 4 bits per pixel, 4 pages of 32 KiB
   in the 128 KiB VRAM (page n at y = 256 n for the VDP commands). docs/msx.md. */
#ifndef VDP_H
#define VDP_H

#define VDP_PAGE_BYTES 0x8000UL
#define VDP_LINE_BYTES 128
#define VDP_LINES 212

void vdp_reg(unsigned char reg, unsigned char value);
void vdp_screen5(void);
void vdp_display(unsigned char on);
void vdp_palette(const unsigned char *rgb, unsigned char count);
/* Write count bytes from src to VRAM address (17 bits). */
void vdp_write(unsigned long address, const unsigned char *src, unsigned int count);
/* Write count bytes from src to VRAM address (17 bits) with OTIR (out.s). */
void vdp_fast_write(unsigned long address, const unsigned char *src, unsigned int count);
/* Write the codes at src in data bank `bank` (msx_runs, $FE: on at the next bank's start, $FF: the end;
   msx_scene.stream) to VRAM address (17 bits); the data window is left on their last bank (out.s's vdp_unpack). */
void vdp_unpack_write(unsigned long address, unsigned int bank, const unsigned char *src);
/* One palette entry from its two bytes (0RRR0BBB, 00000GGG). */
void vdp_palette_entry(unsigned char entry, unsigned char rb, unsigned char g);
/* Show page 0-3. */
void vdp_show_page(unsigned char page);
/* Read count bytes of VRAM from address (17 bits) into dst. */
void vdp_read(unsigned long address, unsigned char *dst, unsigned int count);
void vdp_wait(void);
/* 1 while a VDP command runs. */
unsigned char vdp_command_busy(void);
/* High-speed byte copy of a rectangle (x and width even). */
void vdp_hmmm(unsigned int sx, unsigned int sy, unsigned int dx, unsigned int dy,
              unsigned int nx, unsigned int ny);
/* Pixel-by-pixel write of a nx x ny rectangle from one byte per pixel, colour 0 left
   transparent (LMMC with TIMP). */
void vdp_lmmc_timp(unsigned int dx, unsigned int dy, unsigned int nx, unsigned int ny,
                   const unsigned char *pixels);

/* Fill a rectangle with one colour (HMMV; x and width even). */
void vdp_hmmv(unsigned int dx, unsigned int dy, unsigned int nx, unsigned int ny, unsigned char colour);
/* Pixel copy of a rectangle (LMMM, logical operation IMP: any x). */
void vdp_lmmm(unsigned int sx, unsigned int sy, unsigned int dx, unsigned int dy,
              unsigned int nx, unsigned int ny);
#define VDP_IMP 0x00
#define VDP_TIMP 0x08
/* LMMM with a logical operation (VDP_TIMP: colour 0 of the source left out). */
void vdp_lmmm_op(unsigned int sx, unsigned int sy, unsigned int dx, unsigned int dy,
                 unsigned int nx, unsigned int ny, unsigned char op);
/* Fill a rectangle with one colour, any x (LMMV, IMP). */
void vdp_lmmv(unsigned int dx, unsigned int dy, unsigned int nx, unsigned int ny, unsigned char colour);

#endif

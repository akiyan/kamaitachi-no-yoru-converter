/* V9958 access for SCREEN5. Register writes go through port $99, palette through $9A,
   command registers through $9B (indirect, R#17). The BIOS frame interrupt reads S#0, so
   status reads of S#2 run with interrupts off and select S#0 again before they end. */
#include "vdp.h"

__sfr __at 0x98 VDP_DATA;
__sfr __at 0x99 VDP_CTRL;
__sfr __at 0x9A VDP_PALETTE;
__sfr __at 0x9B VDP_INDIRECT;

void vdp_reg(unsigned char reg, unsigned char value)
{
    __asm__("di");
    VDP_CTRL = value;
    VDP_CTRL = 0x80 | reg;
    __asm__("ei");
}

static unsigned char status2(void)
{
    unsigned char s;
    __asm__("di");
    VDP_CTRL = 2;
    VDP_CTRL = 0x80 | 15;
    s = VDP_CTRL;
    VDP_CTRL = 0;
    VDP_CTRL = 0x80 | 15;
    __asm__("ei");
    return s;
}

void vdp_screen5(void)
{
    vdp_reg(0, 0x06);   /* M4 M3: GRAPHIC 4 */
    vdp_reg(1, 0x22);   /* display off, frame interrupt on, 16x16 sprites */
    vdp_reg(2, 0x1F);   /* page 0 */
    vdp_reg(5, 0xEF);   /* sprite attributes at $7600 (sprites are off) */
    vdp_reg(11, 0x00);
    vdp_reg(6, 0x0F);   /* sprite patterns at $7800 */
    vdp_reg(7, 0x00);   /* backdrop colour 0 */
    vdp_reg(8, 0x0A);   /* 64K VRAM chips, sprites off */
    vdp_reg(9, 0x80);   /* 212 lines, 60 Hz */
    vdp_reg(10, 0x00);
    vdp_reg(14, 0x00);
    vdp_reg(23, 0x00);  /* no vertical scroll */
}

void vdp_display(unsigned char on)
{
    vdp_reg(1, on ? 0x62 : 0x22);
}

void vdp_palette(const unsigned char *rgb, unsigned char count)
{
    /* rgb: count x (red, green, blue), each 0-7 */
    vdp_reg(16, 0);
    while (count--) {
        VDP_PALETTE = (rgb[0] << 4) | rgb[2];
        VDP_PALETTE = rgb[1];
        rgb += 3;
    }
}

volatile unsigned char vdp_busy;    /* streaming to or from VRAM: the frame interrupt leaves the VDP */

void vdp_write(unsigned long address, const unsigned char *src, unsigned int count)
{
    vdp_busy = 1;
    __asm__("di");
    VDP_CTRL = (unsigned char)(address >> 14) & 7;
    VDP_CTRL = 0x80 | 14;
    VDP_CTRL = (unsigned char)address;
    VDP_CTRL = 0x40 | ((unsigned char)(address >> 8) & 0x3F);
    __asm__("ei");
    while (count--)
        VDP_DATA = *src++;
    vdp_busy = 0;
}

extern const unsigned char *vdp_out_src;
extern unsigned int vdp_out_count;
extern unsigned long vdp_out_at;
volatile unsigned char vdp_resumable;   /* vdp_out's stream: the frame interrupt may set vdp_out_at again */
void vdp_out(void);

void vdp_fast_write(unsigned long address, const unsigned char *src, unsigned int count)
{
    vdp_busy = 1;
    __asm__("di");
    vdp_out_at = address;
    vdp_resumable = 1;
    VDP_CTRL = (unsigned char)(address >> 14) & 7;
    VDP_CTRL = 0x80 | 14;
    VDP_CTRL = (unsigned char)address;
    VDP_CTRL = 0x40 | ((unsigned char)(address >> 8) & 0x3F);
    __asm__("ei");
    vdp_out_src = src;
    vdp_out_count = count;
    vdp_out();
    vdp_resumable = 0;
    vdp_busy = 0;
}

extern unsigned int unpack_bank;
void vdp_unpack(void);

void vdp_unpack_write(unsigned long address, unsigned int bank, const unsigned char *src)
{
    vdp_busy = 1;
    __asm__("di");
    vdp_out_at = address;
    vdp_resumable = 1;
    VDP_CTRL = (unsigned char)(address >> 14) & 7;
    VDP_CTRL = 0x80 | 14;
    VDP_CTRL = (unsigned char)address;
    VDP_CTRL = 0x40 | ((unsigned char)(address >> 8) & 0x3F);
    __asm__("ei");
    vdp_out_src = src;
    unpack_bank = bank;
    vdp_unpack();
    vdp_resumable = 0;
    vdp_busy = 0;
}

void vdp_palette_entry(unsigned char entry, unsigned char rb, unsigned char g)
{
    __asm__("di");
    VDP_CTRL = entry;
    VDP_CTRL = 0x80 | 16;
    VDP_PALETTE = rb;
    VDP_PALETTE = g;
    __asm__("ei");
}

void vdp_show_page(unsigned char page)
{
    vdp_reg(2, 0x1F | (page << 5));
}

void vdp_read(unsigned long address, unsigned char *dst, unsigned int count)
{
    __asm__("di");
    VDP_CTRL = (unsigned char)(address >> 14) & 7;
    VDP_CTRL = 0x80 | 14;
    VDP_CTRL = (unsigned char)address;
    VDP_CTRL = (unsigned char)(address >> 8) & 0x3F;
    while (count--)
        *dst++ = VDP_DATA;
    __asm__("ei");
}

void vdp_wait(void)
{
    while (status2() & 0x01)
        ;
}

unsigned char vdp_command_busy(void)
{
    return status2() & 0x01;
}

static void command_regs(unsigned char first)
{
    VDP_CTRL = first;
    VDP_CTRL = 0x80 | 17;           /* R#17: indirect from `first`, auto-increment */
}

void vdp_hmmm(unsigned int sx, unsigned int sy, unsigned int dx, unsigned int dy,
              unsigned int nx, unsigned int ny)
{
    vdp_wait();
    __asm__("di");
    command_regs(32);
    VDP_INDIRECT = sx; VDP_INDIRECT = sx >> 8;
    VDP_INDIRECT = sy; VDP_INDIRECT = sy >> 8;
    VDP_INDIRECT = dx; VDP_INDIRECT = dx >> 8;
    VDP_INDIRECT = dy; VDP_INDIRECT = dy >> 8;
    VDP_INDIRECT = nx; VDP_INDIRECT = nx >> 8;
    VDP_INDIRECT = ny; VDP_INDIRECT = ny >> 8;
    VDP_INDIRECT = 0;               /* CLR (unused) */
    VDP_INDIRECT = 0;               /* ARG: right, down */
    VDP_INDIRECT = 0xD0;            /* HMMM */
    __asm__("ei");
}

void vdp_hmmv(unsigned int dx, unsigned int dy, unsigned int nx, unsigned int ny, unsigned char colour)
{
    vdp_wait();
    __asm__("di");
    command_regs(36);
    VDP_INDIRECT = dx; VDP_INDIRECT = dx >> 8;
    VDP_INDIRECT = dy; VDP_INDIRECT = dy >> 8;
    VDP_INDIRECT = nx; VDP_INDIRECT = nx >> 8;
    VDP_INDIRECT = ny; VDP_INDIRECT = ny >> 8;
    VDP_INDIRECT = colour << 4 | colour;
    VDP_INDIRECT = 0;
    VDP_INDIRECT = 0xC0;            /* HMMV */
    __asm__("ei");
}

void vdp_lmmm_op(unsigned int sx, unsigned int sy, unsigned int dx, unsigned int dy,
                 unsigned int nx, unsigned int ny, unsigned char op)
{
    vdp_wait();
    __asm__("di");
    command_regs(32);
    VDP_INDIRECT = sx; VDP_INDIRECT = sx >> 8;
    VDP_INDIRECT = sy; VDP_INDIRECT = sy >> 8;
    VDP_INDIRECT = dx; VDP_INDIRECT = dx >> 8;
    VDP_INDIRECT = dy; VDP_INDIRECT = dy >> 8;
    VDP_INDIRECT = nx; VDP_INDIRECT = nx >> 8;
    VDP_INDIRECT = ny; VDP_INDIRECT = ny >> 8;
    VDP_INDIRECT = 0;
    VDP_INDIRECT = 0;
    VDP_INDIRECT = 0x90 | op;       /* LMMM */
    __asm__("ei");
}

void vdp_lmmm(unsigned int sx, unsigned int sy, unsigned int dx, unsigned int dy,
              unsigned int nx, unsigned int ny)
{
    vdp_lmmm_op(sx, sy, dx, dy, nx, ny, VDP_IMP);
}

void vdp_lmmv(unsigned int dx, unsigned int dy, unsigned int nx, unsigned int ny, unsigned char colour)
{
    vdp_wait();
    __asm__("di");
    command_regs(36);
    VDP_INDIRECT = dx; VDP_INDIRECT = dx >> 8;
    VDP_INDIRECT = dy; VDP_INDIRECT = dy >> 8;
    VDP_INDIRECT = nx; VDP_INDIRECT = nx >> 8;
    VDP_INDIRECT = ny; VDP_INDIRECT = ny >> 8;
    VDP_INDIRECT = colour;
    VDP_INDIRECT = 0;
    VDP_INDIRECT = 0x80;            /* LMMV, IMP */
    __asm__("ei");
}

void vdp_lmmc_timp(unsigned int dx, unsigned int dy, unsigned int nx, unsigned int ny,
                   const unsigned char *pixels)
{
    unsigned int count = 0, k;
    for (k = ny; k; k--)            /* nx x ny without SDCC's multiplication (in bank 0; this is called from
                                       the second code bank too) */
        count += nx;
    vdp_wait();
    __asm__("di");
    command_regs(36);
    VDP_INDIRECT = dx; VDP_INDIRECT = dx >> 8;
    VDP_INDIRECT = dy; VDP_INDIRECT = dy >> 8;
    VDP_INDIRECT = nx; VDP_INDIRECT = nx >> 8;
    VDP_INDIRECT = ny; VDP_INDIRECT = ny >> 8;
    VDP_INDIRECT = *pixels++;       /* CLR: the first pixel */
    VDP_INDIRECT = 0;               /* ARG: right, down */
    VDP_INDIRECT = 0xB8;            /* LMMC, logical operation TIMP */
    VDP_CTRL = 0x80 | 44;           /* bit 7: no auto-increment, every pixel to R#44 */
    VDP_CTRL = 0x80 | 17;
    __asm__("ei");
    while (--count) {
        unsigned char s;
        do {
            s = status2();
        } while (!(s & 0x80) && (s & 0x01));    /* TR, unless the command ended */
        if (!(s & 0x01))
            break;
        VDP_INDIRECT = *pixels++;
    }
}

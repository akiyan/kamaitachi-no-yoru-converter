/* MSX runtime: the camera flash's shutter (converter/msx/msx_shutter.py; docs/msx.md): a ring of the circle
 * as VDP rectangles in a page, filled with the outside colour (entry 13) and the text put back over the rows
 * of it that have text (page 2, LMMM and TIMP), or copied from the same place of another page (the page kept
 * as it was). The rings wait in a queue and are drawn in turn while the program waits for the next frame
 * (shutter_idle; the text waits for them, the flash's palette steps go first in each frame). A ring's
 * commands are ready in the ROM but for their pages (pass_ready); the text's are made from the ring's
 * rectangles and the rows with text (pass). Both are loops in assembly (in C a ring of 150 rectangles took
 * 6 frames of the Z80; made in assembly, 126 took 3). Linked to RAM (msx_rom). */
#include "layout.h"
#include "bank.h"
#include "scene.h"
#include "shutter.h"
#include "text.h"
#include "vdp.h"

#define DATA_WINDOW 0x8000U
#define TEXT_PAGE 2
#define GLYPH_ROWS 15                   /* text.c's CELL_H */
#define LMMM_TIMP 0x98

/* The ring each of the flash's steps queues (scene.c's flash_steps; | RING_COPY: copied from the page kept):
   2 frames before the source's step that shows it, as a ring takes 2-3 frames (openMSX, 2026-11-25: the
   VDP's 1.3 frames for ring 1's 126 rectangles, the Z80's setting up each, the frame interrupt's music); the
   closing circle's last (32) in the white. Ring 0 is drawn before the flash shows (shutter_begin). */
#define RING_COPY 0x80
#define NO_RING 0xFF
static const unsigned char step_rings[] = {
    1, NO_RING, 2, NO_RING, NO_RING, NO_RING, 3, NO_RING, NO_RING, NO_RING, NO_RING, RING_COPY | 4,
    NO_RING, RING_COPY | 5, NO_RING, RING_COPY | 6, NO_RING, RING_COPY | 7, NO_RING, RING_COPY | 8, NO_RING,
    NO_RING
};

extern volatile unsigned int frames;    /* main.c */

/* R#32-R#46 of the text's command: SX, SY, DX, DY, NX, NY (low, high), CLR, ARG, CMD. */
static unsigned char block[15];
static unsigned char block_first, clip_top, clip_bottom;   /* the ring's first register: R#32 or R#36 */
static const unsigned char *cur;        /* the pass's next command or rectangle */
static unsigned char left;              /* its commands or rectangles left */
static unsigned char ready;             /* the pass is a ring's (pass_ready), else the text's (pass) */
static unsigned char pass_frame;        /* the pass stops when the frame count's low byte is no longer this */
static unsigned char kept, drawn;       /* the page kept as it was, the page drawn in */
#define QUEUE 8
static unsigned char queue[QUEUE], queue_in, queue_out;     /* the rings to draw (| RING_COPY) */
static unsigned char text_ring;         /* the closing ring whose text goes back over it next (NO_RING: none) */

/* The text over the pass's rectangles within rows [clip_top, clip_bottom), each as `block`'s LMMM after the
   last command ended (S#2's CE, read with interrupts off as vdp.c's), until the frame ends (cur and left
   kept); the rectangles come by rows, so the pass ends at the first below the text. */
static void pass(void) __naked
{
    __asm
        ld      a, (_left)
        or      a
        ret     z
        ld      b, a
        ld      hl, (_cur)
09001$:
        ld      a, (_frames)
        ld      c, a
        ld      a, (_pass_frame)
        cp      c
        jp      nz, 09007$
        push    bc
        ld      a, (hl)                 ; x / 2
        add     a, a
        ld      (_block + 0), a         ; SX
        ld      (_block + 4), a         ; DX
        inc     hl
        ld      c, (hl)                 ; y
        inc     hl
        ld      a, (_clip_bottom)
        cp      c
        jp      z, 09009$               ; below the text: the rest too
        jp      c, 09009$
        ld      a, (hl)                 ; width / 2: NX, 256 at most
        add     a, a
        ld      (_block + 8), a
        ld      a, #0
        adc     a, a
        ld      (_block + 9), a
        inc     hl
        ld      a, c
        add     a, (hl)                 ; y + height
        inc     hl
        ld      d, a
        ld      a, (_clip_bottom)
        cp      d
        jr      nc, 09002$
        ld      d, a
09002$:
        ld      a, (_clip_top)
        cp      c
        jr      c, 09003$
        ld      c, a
09003$:
        ld      a, d
        sub     c
        jr      z, 09006$
        jr      c, 09006$
        ld      (_block + 10), a        ; NY
        ld      a, c
        ld      (_block + 2), a         ; SY
        ld      (_block + 6), a         ; DY
09004$:
        di
        ld      a, #2
        out     (0x99), a
        ld      a, #0x8F
        out     (0x99), a
        in      a, (0x99)
        rra                             ; CE
        ld      a, #0
        out     (0x99), a
        ld      a, #0x8F
        out     (0x99), a
        jr      nc, 09005$
        ei
        jr      09004$
09005$:
        ld      a, #32
        out     (0x99), a
        ld      a, #0x91                ; R#17: auto-increment
        out     (0x99), a
        push    hl
        ld      hl, #_block
        ld      c, #0x9B
        outi
        outi
        outi
        outi
        outi
        outi
        outi
        outi
        outi
        outi
        outi
        outi
        outi
        outi
        outi
        pop     hl
        ei
09006$:
        pop     bc
        dec     b
        jp      nz, 09001$
09007$:
        ld      (_cur), hl
        ld      a, b
        ld      (_left), a
        ret
09009$:
        pop     bc
        xor     a
        ld      (_left), a
        ret
    __endasm;
}

/* A ring's commands as they are, each after the last ended, the page kept (SY's high byte) and the page
   drawn (DY's) put in, until the frame ends (cur and left kept). */
static void pass_ready(void) __naked
{
    __asm
        ld      a, (_left)
        or      a
        ret     z
        ld      hl, (_cur)
        ld      a, (_drawn)
        ld      d, a
        ld      a, (_kept)
        ld      e, a
09101$:
        ld      a, (_frames)
        ld      b, a
        ld      a, (_pass_frame)
        cp      b
        jr      nz, 09107$
09104$:
        di
        ld      a, #2
        out     (0x99), a
        ld      a, #0x8F
        out     (0x99), a
        in      a, (0x99)
        rra                             ; CE
        ld      a, #0
        out     (0x99), a
        ld      a, #0x8F
        out     (0x99), a
        jr      nc, 09105$
        ei
        jr      09104$
09105$:
        ld      a, (_block_first)
        out     (0x99), a
        ld      b, a
        ld      a, #0x91                ; R#17: auto-increment
        out     (0x99), a
        ld      c, #0x9B
        ld      a, b
        cp      #36
        jr      z, 09108$
        outi                            ; SX
        outi
        outi                            ; SY, the page kept
        out     (c), e
09108$:
        outi                            ; DX
        outi
        outi                            ; DY, the page drawn
        out     (c), d
        outi                            ; NX, NY, CLR, ARG, CMD
        outi
        outi
        outi
        outi
        outi
        outi
        ei
        ld      a, (_left)
        dec     a
        ld      (_left), a
        jr      nz, 09101$
        ret
09107$:
        ld      (_cur), hl
        ret
    __endasm;
}

static const unsigned char *shutter_part(unsigned char n)
{
    return (const unsigned char *)(DATA_WINDOW + ((const unsigned int *)DATA_WINDOW)[n]);
}

/* The next pass: the text over the ring just filled, or the next ring's; 0: none. */
static unsigned char next_pass(void)
{
    unsigned char r;
    if (text_ring != NO_RING) {
        cur = shutter_part(SHUTTER_RINGS + text_ring);
        text_ring = NO_RING;
        ready = 0;
        clip_top = text_top;            /* the text so far (it goes on meanwhile) */
        clip_bottom = text_bottom;
    } else {
        if (queue_out == queue_in)
            return 0;
        r = queue[queue_out++ & (QUEUE - 1)];
        cur = shutter_part(r & ~RING_COPY);
        ready = 1;
        block_first = 32;
        if (!(r & RING_COPY)) {
            block_first = 36;
            if (text_top < text_bottom)
                text_ring = r;
        }
    }
    left = *cur++;
    return 1;
}

/* The rings queued, until the frame ends (the next command's start). */
static void work(void)
{
    unsigned int before = data_bank_now;
    data_bank(SHUTTER_BANK);
    pass_frame = (unsigned char)frames;
    while (left || next_pass()) {
        if (ready)
            pass_ready();
        else
            pass();
        if (left)
            break;
    }
    data_bank(before);
}

unsigned char shutter_queued(void)
{
    return left || text_ring != NO_RING || queue_out != queue_in;
}

unsigned int shutter_start(unsigned char lead)
{
    unsigned int now;
    __asm__("di");
    now = frames;
    __asm__("ei");
    if (text_input_known && now - text_input_at < lead)
        return text_input_at;           /* the source's lead counts from the press (the page clear between) */
    return now;
}

void shutter_begin(unsigned char shown)
{
    kept = shown;
    drawn = shown ^ 3;
    block[1] = block[5] = block[9] = block[11] = block[12] = block[13] = 0;
    block[3] = TEXT_PAGE;               /* SY's high byte */
    block[7] = drawn;                   /* DY's */
    block[14] = LMMM_TIMP;
    left = 0;
    text_ring = NO_RING;
    queue_in = queue_out = 0;
    if (text_top < text_bottom)
        vdp_hmmm(0, ((unsigned int)kept << 8) + text_top, 0, ((unsigned int)drawn << 8) + text_top, 256,
                 text_bottom - text_top);
    queue[queue_in++] = 0;
    while (shutter_queued())
        work();
    vdp_wait();
}

void shutter_steps(unsigned char done, unsigned char to)
{
    unsigned char r;
    while (done != to) {
        r = step_rings[++done];
        if (r != NO_RING)
            queue[queue_in++ & (QUEUE - 1)] = r;
    }
}

void shutter_idle(void)
{
    if (shutter_queued())
        work();
    else
        __asm__("halt");
}

void shutter_end(void)
{
    left = 0;
    text_ring = NO_RING;
    queue_out = queue_in;
}

void shutter_glyph(unsigned int x, unsigned int y, unsigned int width)
{
    if (scene_text_both)
        vdp_lmmm_op(x, ((unsigned int)TEXT_PAGE << 8) + y, x, BACK_Y + y, width, GLYPH_ROWS, VDP_TIMP);
}

// Standalone XGM playlist. Uses only the SGDK driver and default font.
#include <genesis.h>

// md_player.py appends the big-endian catalog at SGDK's ROM_END.
typedef struct {
    const u8 *music;
    u16 song, seconds;
    char title[32];
} Track;
_Static_assert(sizeof(Track) == 40, "track layout");
typedef struct {
    u16 count;
    Track tracks[];
} Catalog;

#define ROWS 8
enum State { PLAYING, PAUSED, STOPPED, GAP };

static void drawList(const Catalog *list, u16 index)
{
    char buf[48];
    u16 first = index - index % ROWS;
    for (u16 i = first; i < first + ROWS; i++) {
        u16 row = 8 + (i - first) * 2;
        VDP_clearText(2, row, 36);
        if (i < list->count) {
            VDP_setTextPalette(i == index ? PAL1 : PAL0);
            sprintf(buf, "%c%02u  %s", i == index ? '>' : ' ', i + 1, list->tracks[i].title);
            VDP_drawText(buf, 2, row);
        }
    }
    VDP_setTextPalette(PAL0);
    sprintf(buf, "TRACK %02u/%02u   ID %03u", index + 1, list->count, list->tracks[index].song);
    VDP_drawText(buf, 2, 3);
}

static void drawStatus(enum State state, bool repeat, u16 elapsed, u16 total)
{
    const char *labels[] = {"PLAY", "HOLD", "STOP", "NEXT"};
    char buf[48];
    sprintf(buf, "%s  %02u:%02u / %02u:%02u       %s", labels[state],
            elapsed / 60, elapsed % 60, total / 60, total % 60,
            repeat ? "REPEAT ONE" : "PLAY ALL  ");
    VDP_setTextPalette(PAL2);
    VDP_drawText(buf, 2, 5);
    VDP_setTextPalette(PAL0);
}

int main(bool hardReset)
{
    const Catalog *list = (const Catalog *) ROM_END;
    const u16 count = list->count;
    const u16 hz = IS_PAL_SYSTEM ? 50 : 60;
    u16 index = 0, previous = 0, wait = 0, elapsed = 0;
    bool repeat = FALSE, start = TRUE;
    enum State state = STOPPED;

    PAL_setColor(0, RGB24_TO_VDPCOLOR(0x0c1834));
    PAL_setColor(31, RGB24_TO_VDPCOLOR(0xffca60));
    PAL_setColor(47, RGB24_TO_VDPCOLOR(0x62ebdc));
    VDP_setTextPalette(PAL2);
    VDP_drawText("XGM PLAYLIST                 MD / 16", 2, 1);
    VDP_drawText("UP/DOWN TRACK        LEFT/RIGHT PAGE", 2, 24);
    VDP_drawText("A/START PLAY-PAUSE   B STOP   C MODE", 2, 26);

    while (TRUE) {
        SYS_doVBlankProcess();
        u16 buttons = JOY_readJoypad(JOY_1);
        u16 pressed = buttons & ~previous;
        previous = buttons;
        bool redraw = pressed != 0;
        if (pressed & BUTTON_C) {
            repeat = !repeat;
            XGM_setLoopNumber(repeat ? -1 : 0);
        }
        if (pressed & (BUTTON_UP | BUTTON_DOWN | BUTTON_LEFT | BUTTON_RIGHT)) {
            u16 step = (pressed & (BUTTON_LEFT | BUTTON_RIGHT)) ? ROWS % count : 1;
            if (pressed & (BUTTON_UP | BUTTON_LEFT)) step = count - step;
            index = (index + step) % count;
            start = TRUE;
        } else if (pressed & BUTTON_B) {
            XGM_stopPlay();
            state = STOPPED;
            elapsed = 0;
        } else if (pressed & (BUTTON_A | BUTTON_START)) {
            if (state == PLAYING) {
                XGM_pausePlay();
                state = PAUSED;
            } else if (state == PAUSED) {
                XGM_resumePlay();
                state = PLAYING;
                wait = 4;
            } else start = TRUE;
        } else if (state == GAP && !--wait) {
            if (!repeat) index = (index + 1) % count;
            start = TRUE;
        } else if (state == PLAYING) {
            if (wait) wait--;
            else if (!XGM_isPlaying()) {
                XGM_stopPlay();
                state = GAP;
                wait = hz;
                redraw = TRUE;
            } else {
                u16 time = XGM_getElapsed() / 60;
                if (time != elapsed) redraw = TRUE;
                elapsed = time;
            }
        }
        if (start) {
            if (state == PLAYING || state == PAUSED) {
                XGM_stopPlay();
                SYS_doVBlankProcess();
            }
            drawList(list, index);
            XGM_setLoopNumber(repeat ? -1 : 0);
            XGM_startPlay(list->tracks[index].music);
            state = PLAYING;
            elapsed = 0;
            wait = 4; // Z80 play/resume is asynchronous.
            start = FALSE;
            redraw = TRUE;
        }
        if (redraw) drawStatus(state, repeat, elapsed, list->tracks[index].seconds);
    }
}

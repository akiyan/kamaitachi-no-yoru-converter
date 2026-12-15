// The browser appends this big-endian catalog at SGDK's ROM_END. Keep the
// sample's MusicTrack and XD3 tables so its player and visualizer work as-is.
#include <genesis.h>
#include "tracklist.h"
#include "xd3.h"

typedef struct {
    const u8 *data;
    u16 duration, loopDuration;
    char title[32];
} Track;
_Static_assert(sizeof(Track) == 40, "md_player.py catalog layout");

MusicTrack musicTracks[MAX_MUSIC];
u16 numMusic;

void loadAlbum(XD3 *infos)
{
    const u16 *count = (const u16 *) ROM_END;
    const Track *tracks = (const Track *) (count + 1);
    numMusic = *count;
    for (u16 i = 0; i < numMusic; ++i) {
        const Track *t = &tracks[i];
        musicTracks[i] = (MusicTrack) { t->data, t->title, Z80_DRIVER_XGM };
        infos[i] = (XD3) { t->title, "KAMAITACHI NO YORU", "", "", "", "",
                           t->duration, t->loopDuration };
    }
}

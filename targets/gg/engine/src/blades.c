/* The order the two blades of $1E / $14 pass the window's cells (gg_scene.blades, layout.h), in bank 1
 * (gg_rom BANKED_SOURCES): text.c maps it into slot 1 to read it. */
#include "layout.h"

const unsigned int blade_order[360] = SCENE_BLADES;

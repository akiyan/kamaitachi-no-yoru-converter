#ifndef _CREDITS_H_
#define _CREDITS_H_

#include <genesis.h>

/* 0: not started, 1: scrolling, 2: stopped on the last lines (read by the checks). */
extern volatile u16 port_credits;
extern volatile u16 port_credits_pixel;

/* Start the source staff roll on `plane`, using CRD_SLOT_TILES * 8 tiles from `tileBase`.
 * The plane must be free of text; its name table is rewritten. */
void CRD_start(VDPPlane plane, u16 tileBase, u16 palette);
/* Advance one frame. Call once per frame before SYS_doVBlankProcess(). */
void CRD_tick(void);
bool CRD_isActive(void);
/* Tiles needed by CRD_start (0 when the build has no staff roll). */
u16 CRD_tileCount(void);
/* The roll's tile buffer, idle while it does not run, for other effects to borrow (NULL, 0 without a roll). */
void *CRD_scratch(u16 *bytes);

#endif

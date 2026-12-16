/* The blades and the round iris (blades.c, the third code bank). */
#ifndef BLADES_H
#define BLADES_H

void blade_use(unsigned char table, unsigned char open) __banked;
unsigned char blade_steps(unsigned int frame) __banked;
void blade_rows(unsigned char from, unsigned char to) __banked;

#endif

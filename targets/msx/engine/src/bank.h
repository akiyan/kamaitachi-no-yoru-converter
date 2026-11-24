/* The ASCII16 data window (page 2, register $7000). The frame interrupt (music.c) reads the
   songs through it too and puts back data_bank_now before it returns. */
#ifndef BANK_H
#define BANK_H

extern volatile unsigned char data_bank_now;

void data_bank(unsigned char bank);

#endif

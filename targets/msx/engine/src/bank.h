/* The ASCII16 data window (page 2, register $7000). data_bank_now mirrors the register (it
   cannot be read), for code in the frame interrupt that switches banks and puts it back. */
#ifndef BANK_H
#define BANK_H

extern volatile unsigned char data_bank_now;

void data_bank(unsigned char bank);

#endif

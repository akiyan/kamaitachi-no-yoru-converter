/* The ASCII16-X data window (page 2): bank n's low 8 bits written to $7000 + (n >> 8) x $100 (the
   high 4 come from the address). data_bank_now mirrors the register (it cannot be read), for code in
   the frame interrupt that switches banks and puts it back. data_bank is far.s's, in RAM. */
#ifndef BANK_H
#define BANK_H

extern volatile unsigned int data_bank_now;

void data_bank(unsigned int bank);

#endif

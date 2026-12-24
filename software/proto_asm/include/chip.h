#ifndef CHIP_H
#define CHIP_H

#include "mc_asm.h"
#include "sc_asm.h"

// All cores of one run, and the checks between them (assembler_design.md §4.1).

typedef struct {
    const Program *source;
    bool           has_main;
    McProgram      main;
    ScProgram      programs[SC_COUNT];  // the sub-cores in the source, in order
    int            count;
} Chip;

// Problems go to `d`; the chip is only valid if there are no errors. Free it in either case.
void chip_assemble(Chip *chip, const Program *source, Diag *d);
void chip_free(Chip *chip);

void chip_write_image(const Chip *chip, const Diag *d, Image *img);
void chip_write_listing(const Chip *chip, FILE *out);

#endif

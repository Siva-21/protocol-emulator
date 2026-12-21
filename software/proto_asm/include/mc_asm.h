#ifndef MC_ASM_H
#define MC_ASM_H

#include <stdint.h>

#include "diag.h"
#include "reader.h"

// Main-core assembler: the lines of `main` -> the words of its SRAM
// (assembler_design.md §3.7; encodings: Main Subsystem specification, Appendix A).

enum { MC_WORDS = 512 };            // SRAM: code, data and host buffers

// A label or an `.equ`
typedef struct {
    Span    name;
    bool    label;
    Span    value;                  // `.equ`: the first token of its value
    int     state;                  // `.equ`: MC_NEW, MC_BUSY, MC_DONE or MC_FAILED
    int32_t number;                 // a label's address, or the value of the `.equ`
} McSymbol;

enum { MC_NEW, MC_BUSY, MC_DONE, MC_FAILED };

// A line that puts words into memory
typedef struct {
    Span at;                        // the instruction or directive
    int  address, count;
} McItem;

typedef struct {
    Span      at;                   // its `.core` line, or the top of the file
    uint16_t  words[MC_WORDS];
    int       size;                 // words used, from address 0
    McSymbol *symbols;              // in source order
    size_t    symbol_count;
    McItem   *items;                // in address order
    size_t    item_count;
} McProgram;

// Problems go to `d`; the program is only valid if there are no errors. Free it in either case.
void mc_assemble(McProgram *prog, const CoreSource *in, Diag *d);
void mc_free(McProgram *prog);

#endif

#ifndef SC_ASM_H
#define SC_ASM_H

#include <stdint.h>
#include <stdio.h>

#include "diag.h"
#include "image.h"
#include "sc_isa.h"

// Sub-core assembler: one source file -> one program for one sub-core.

typedef struct {
    Span    label;
    uint8_t cond;
    Span    t_label, f_label;           // len 0 if the line could not be read
    uint8_t t, f;
    bool    pe;
    uint8_t osel, pop;
    uint8_t ops[2];
    Span    disp_at;                    // the `DISP` action; line 0 if there is none
} ScState;

// A configuration field the source sets, for the listing and the metadata.
typedef struct {
    int    word;                        // CFG_* offset
    char   name[20];                    // e.g. T1_CTL.RLD
    char   value[48];
    size_t line;
} ScField;

typedef struct {
    Span    at;                         // the output's name in `.out`; line 0 if there is none
    int     pad;                        // PAD_CFG index, or -1
    Span    pad_at;
    uint8_t mode, idle, init;
    Span    name;                       // `name=`; line 0 if there is none
} ScOutput;

typedef struct {
    const Source *src;
    int           sc;                   // target sub-core, 0-3
    ScState      *states;               // a state's number is its index
    size_t        state_count;
    uint16_t      cfg[SC_CFG_WORDS];
    size_t        cfg_line[SC_CFG_WORDS];   // 0 if the source does not set the word
    ScField      *fields;
    size_t        field_count;
    ScOutput      outputs[SC_OUTPUTS];
    int           tap_pad, tap_count;   // `.tap`: first pad and number of pads (0: none)
    Span          tap_at;
    Span          event_names[SC_EVENTS];   // `name=` of `.evu`; line 0 if there is none
    Span          entry_label;          // line 0 if there is no `.entry`
    uint8_t       entry;
} ScProgram;

// Read and check a program. Problems go to `d`; the program is only valid if
// there are no errors. Free it in either case.
void sc_assemble(ScProgram *prog, const Source *src, int sc, Diag *d);
void sc_free(ScProgram *prog);

uint32_t sc_encode_state(const ScState *s);

void sc_write_image(const ScProgram *prog, const Diag *d, Image *img);
void sc_write_listing(const ScProgram *prog, FILE *out);

#endif

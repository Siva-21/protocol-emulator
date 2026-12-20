#ifndef SC_ISA_H
#define SC_ISA_H

#include <stdint.h>

// Sub-core names and numbers, from architecture 1.0 §4 and §6. The position of
// a name in a table is its code in the hardware.

#define SC_CFG_WORDS 34
#define SC_ROWS      16
#define SC_OUTPUTS   6
#define SC_EVENTS    4
#define PAD_COUNT    15

extern const char *const SC_CONDITIONS[32];     // §4.3
extern const char *const SC_MICRO_OPS[32];      // §4.5
extern const char *const SC_PIN_CODES[8];       // §4.4; code 4 is written `^`
extern const char *const SC_INPUTS[16];         // input pins
extern const char *const SC_PADS[PAD_COUNT];    // output pins, by PAD_CFG index (§6.3)

enum {
    OP_NOP = 0, OP_SA_LOAD = 1, OP_CNT_LDF = 13, OP_SA_SKIP = 27, OP_DISP = 31,
};
enum { PIN_TOGGLE = 4 };
enum { OSEL_LANES = 6, OSEL_GROUP = 7 };        // §4.1
enum { GROUP_RELEASE = 6, GROUP_IDLE = 7 };     // POP with OSEL 7

// Configuration words, as offsets from 0x10 in the window (§4.11)
enum {
    CFG_T1 = 0, CFG_T2 = 4, CFG_SA = 11, CFG_SB = 12, CFG_EVU = 13, CFG_OUT = 17, CFG_SEQ = 24,
};

// Chip addresses (§6.1, §6.2)
#define SC_WINDOW(n)  (0x1000 + 0x80 * (n))
#define SC_CFG_BASE   0x10
#define SC_PROG_BASE  0x40
#define PAD_CFG_BASE  0x1800

#endif

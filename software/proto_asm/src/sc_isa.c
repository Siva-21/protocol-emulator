#include "sc_isa.h"

#define INPUTS \
    "ui0", "ui1", "ui2", "ui3", "ui4", "ui5", "ui6", "ui7", \
    "uio0", "uio1", "uio2", "uio3", "uio4", "uio5", "uio6", "uio7"

const char *const SC_CONDITIONS[32] = {
    "E0", "E1", "E2", "E3", "T1P", "T1C", "T2P", "T2C",
    "SAD", "SBD", "CNT0", "SBIT", "MATCH", "TXNE", "TXTAG", "EXT",
    INPUTS,
};

const char *const SC_MICRO_OPS[32] = {
    "NOP", "SA.LOAD", "SA.STEP", "SA.STOP", "SB.ARM", "SB.STEP", "SB.PUSH", "SB.STOP",
    "T1.GO", "T1.STOP", "T2.GO", "T2.STOP", "CNT.LDP", "CNT.LDF", "CNT.LDB", "CNT.DEC",
    "CLR.E0", "CLR.E1", "CLR.E2", "CLR.E3", "CLR.EXT", "SIG0", "SIG1", "NTF1",
    "NTF2", "NTF3", "MARK", "SA.SKIP", "HALT", "CNT.INC", "CAP", "DISP",
};

const char *const SC_PIN_CODES[8] = { "", "0", "1", "Z", "^", "SA", "AUX", "IDLE" };

const char *const SC_INPUTS[16] = { INPUTS };

const char *const SC_PADS[PAD_COUNT] = {
    "uo1", "uo2", "uo3", "uo4", "uo5", "uo6", "uo7",
    "uio0", "uio1", "uio2", "uio3", "uio4", "uio5", "uio6", "uio7",
};

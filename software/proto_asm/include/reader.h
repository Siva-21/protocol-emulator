#ifndef READER_H
#define READER_H

#include "diag.h"

// First pass: follow `.core` and `.include` and sort the lines by core
// (assembler_design.md §3). Everything else is left to the core's assembler.

enum { CORE_MAIN, CORE_SC0, CORE_SC1, CORE_SC2, CORE_SC3, CORE_COUNT };
extern const char *const CORE_NAMES[CORE_COUNT];

typedef struct {
    const Source *src;
    size_t        line;
} SourceLine;

typedef struct {
    Span        at;             // its `.core` line; line 0 if the core is not in the source
    SourceLine *lines;          // without empty lines and comments
    size_t      count;
    bool        incomplete;     // an error left lines out: checking it would give false errors
} CoreSource;

typedef struct {
    SourceFile **files;
    size_t       file_count;
    Source     **sources;
    size_t       source_count;
    bool         whole_chip;
    CoreSource   cores[CORE_COUNT];
} Program;

// `core` is the one given with --core, or -1 for a whole chip. False with errno
// set if `path` itself cannot be read; other problems go to `d`. Free in either case.
bool program_read(Program *prog, const char *path, int core, Diag *d);
void program_free(Program *prog);

#endif

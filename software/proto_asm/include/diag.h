#ifndef DIAG_H
#define DIAG_H

#include <stdbool.h>
#include <stddef.h>

#include "source.h"

// Error messages (assembler_design.md §5).

typedef struct {
    int    errors;
    char **warnings;            // the message of each warning, for the metadata
    size_t warning_count;
    // state of the message being printed
    bool   color, open, after_marker;
    int    gutter;
    const Source *repeated;     // file of the message, if it is used more than once
} Diag;

void diag_init(Diag *d);
void diag_free(Diag *d);

// Start a message. It can be followed by one diag_label (text next to the
// marker) and then any number of diag_note and diag_help.
void diag_error(Diag *d, const char *code, Span at, const char *fmt, ...)
    __attribute__((format(printf, 4, 5)));
void diag_warning(Diag *d, const char *code, Span at, const char *fmt, ...)
    __attribute__((format(printf, 4, 5)));
void diag_label(Diag *d, const char *fmt, ...) __attribute__((format(printf, 2, 3)));
void diag_note(Diag *d, const char *fmt, ...) __attribute__((format(printf, 2, 3)));
void diag_help(Diag *d, const char *fmt, ...) __attribute__((format(printf, 2, 3)));
void diag_end(Diag *d);         // after the last message

#endif

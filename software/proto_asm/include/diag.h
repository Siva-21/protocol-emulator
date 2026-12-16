#ifndef DIAG_H
#define DIAG_H

#include <stdbool.h>
#include <stddef.h>

// Source files and error messages (assembler_design.md §5).

typedef struct {
    const char  *path;
    char        *text;
    size_t       len;
    const char **lines;         // start of each line; lines[i] is line i + 1
    size_t       line_count;
} Source;

// A piece of one source line.
typedef struct {
    const Source *src;
    size_t        line;         // from 1
    size_t        col;          // from 0
    size_t        len;
} Span;

bool source_load(Source *src, const char *path);    // false with errno set
void source_free(Source *src);
const char *source_line(const Source *src, size_t line, size_t *len);
const char *span_text(Span at);                     // not NUL-terminated: use at.len
bool span_is(Span at, const char *text);

// For printing a span with "%.*s"
#define SPAN(at) (int)(at).len, span_text(at)

typedef struct {
    int    errors;
    char **warnings;            // the message of each warning, for the metadata
    size_t warning_count;
    // state of the message being printed
    bool   color, open, after_marker;
    int    gutter;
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

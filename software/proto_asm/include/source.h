#ifndef SOURCE_H
#define SOURCE_H

#include <stdbool.h>
#include <stddef.h>
#include <sys/types.h>

// Source files, and pieces of them for messages.

// A file on disk. There is one, however often it is included.
typedef struct {
    char        *path;
    char        *text;
    size_t       len;
    const char **lines;         // start of each line; lines[i] is line i + 1
    size_t       line_count;
    dev_t        dev;           // with `ino`: the same file, whatever its path looks like
    ino_t        ino;
    int          index;         // position in `sources` of the metadata
    int          uses;          // times it is read: 1 + repeated includes
} SourceFile;

typedef struct Source Source;

// A piece of one source line.
typedef struct {
    const Source *src;
    size_t        line;         // from 1
    size_t        col;          // from 0
    size_t        len;
} Span;

// One use of a file: a file included twice has two Sources.
struct Source {
    const SourceFile *file;
    Span              from;     // the `.include`; line 0 for the top file
    const char       *core;     // the `.core` it is included for, or NULL with --core
};

bool source_file_load(SourceFile *file, const char *path);      // false with errno set
void source_file_free(SourceFile *file);

const char *source_line(const Source *src, size_t line, size_t *len);
const char *span_text(Span at);                     // not NUL-terminated: use at.len
bool span_is(Span at, const char *text);

// For printing a span with "%.*s"
#define SPAN(at) (int)(at).len, span_text(at)

// Where `at` is, for a note in a message about `here`: "line 3", or
// "line 3 of uart_tx.s" in another file. Valid until the next call.
const char *span_place(Span at, Span here);

// "chip.s:8", or "body.s:2, included from chip.s:8": how a source got included.
// Valid until the next call.
const char *source_included_from(const Source *src);

#endif

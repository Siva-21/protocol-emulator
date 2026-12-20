#include "diag.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "util.h"

#define RED    "\033[1;31m"
#define YELLOW "\033[1;33m"
#define BLUE   "\033[1;34m"
#define BOLD   "\033[1m"
#define RESET  "\033[0m"

void diag_init(Diag *d)
{
    *d = (Diag){ .color = isatty(STDERR_FILENO) && !getenv("NO_COLOR") };
}

void diag_free(Diag *d)
{
    for (size_t i = 0; i < d->warning_count; i++)
        free(d->warnings[i]);
    free(d->warnings);
    *d = (Diag){0};
}

static const char *color(const Diag *d, const char *code)
{
    return d->color ? code : "";
}

// Finish the marker line, if it is still open.
static void end_marker(Diag *d)
{
    if (d->after_marker)
        fprintf(stderr, "%s\n", color(d, RESET));
    d->after_marker = false;
}

static void include_note(Diag *d);

void diag_end(Diag *d)
{
    if (!d->open)
        return;
    include_note(d);
    end_marker(d);
    fputc('\n', stderr);
    d->open = false;
}

static void start(Diag *d, const char *kind, const char *kind_color, const char *code, Span at,
                  const char *message)
{
    size_t len;
    const char *line = source_line(at.src, at.line, &len);

    diag_end(d);
    d->gutter = snprintf(NULL, 0, "%zu", at.line);
    if (d->gutter < 2)
        d->gutter = 2;

    const char *blue = color(d, BLUE), *reset = color(d, RESET);
    fprintf(stderr, "%s%s[%s]%s%s: %s%s\n", color(d, kind_color), kind, code, reset,
            color(d, BOLD), message, reset);
    fprintf(stderr, "%*s%s-->%s %s:%zu:%zu\n", d->gutter, "", blue, reset, at.src->file->path, at.line,
            at.col + 1);
    fprintf(stderr, "%s%*s |%s\n", blue, d->gutter, "", reset);
    fprintf(stderr, "%s%*zu |%s %.*s\n", blue, d->gutter, at.line, reset, (int)len, line);
    fprintf(stderr, "%s%*s |%s ", blue, d->gutter, "", reset);
    for (size_t i = 0; i < at.col; i++)
        fputc(i < len && line[i] == '\t' ? '\t' : ' ', stderr);
    fputs(color(d, kind_color), stderr);
    for (size_t i = 0; i < (at.len ? at.len : 1); i++)
        fputc('^', stderr);
    d->open = d->after_marker = true;
    d->repeated = at.src->from.line && at.src->file->uses > 1 ? at.src : NULL;
}

void diag_error(Diag *d, const char *code, Span at, const char *fmt, ...)
{
    StrBuf message = {0};
    va_list ap;

    va_start(ap, fmt);
    str_vadd(&message, fmt, ap);
    va_end(ap);
    start(d, "error", RED, code, at, message.text);
    str_free(&message);
    d->errors++;
}

void diag_warning(Diag *d, const char *code, Span at, const char *fmt, ...)
{
    StrBuf message = {0}, saved = {0};
    va_list ap;

    va_start(ap, fmt);
    str_vadd(&message, fmt, ap);
    va_end(ap);
    start(d, "warning", YELLOW, code, at, message.text);

    str_add(&saved, "%s:%zu: %s: %s", at.src->file->path, at.line, code, message.text);
    str_free(&message);
    d->warnings = xrealloc(d->warnings, (d->warning_count + 1) * sizeof *d->warnings);
    d->warnings[d->warning_count++] = saved.text;
}

void diag_label(Diag *d, const char *fmt, ...)
{
    va_list ap;

    (void)d;
    va_start(ap, fmt);
    fputc(' ', stderr);
    vfprintf(stderr, fmt, ap);
    va_end(ap);
}

static void footer(Diag *d, const char *kind, const char *fmt, va_list ap)
{
    const char *blue = color(d, BLUE), *reset = color(d, RESET);

    if (d->after_marker) {
        end_marker(d);
        fprintf(stderr, "%s%*s |%s\n", blue, d->gutter, "", reset);
    }
    fprintf(stderr, "%s%*s =%s %s%s%s: ", blue, d->gutter, "", reset, color(d, BOLD), kind, reset);
    vfprintf(stderr, fmt, ap);
    fputc('\n', stderr);
}

void diag_note(Diag *d, const char *fmt, ...)
{
    va_list ap;

    va_start(ap, fmt);
    footer(d, "note", fmt, ap);
    va_end(ap);
}

// Say which use of a repeated file a message is about: once, before any help.
static void include_note(Diag *d)
{
    const Source *src = d->repeated;

    d->repeated = NULL;
    if (src && src->core)
        diag_note(d, "for `%s`, this file is included from %s", src->core, source_included_from(src));
    else if (src)
        diag_note(d, "this file is included from %s", source_included_from(src));
}

void diag_help(Diag *d, const char *fmt, ...)
{
    va_list ap;

    include_note(d);
    va_start(ap, fmt);
    footer(d, "help", fmt, ap);
    va_end(ap);
}

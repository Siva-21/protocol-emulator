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

bool source_load(Source *src, const char *path)
{
    *src = (Source){ .path = path };
    src->text = (char *)read_file(path, &src->len);
    if (!src->text)
        return false;

    size_t start = 0;
    if (src->len >= 3 && memcmp(src->text, "\xEF\xBB\xBF", 3) == 0)
        start = 3;              // byte order mark added by some editors
    for (size_t i = start; i <= src->len; i++)
        if (i == start || src->text[i - 1] == '\n') {
            if (src->line_count % 256 == 0)
                src->lines = xrealloc(src->lines, (src->line_count + 256) * sizeof *src->lines);
            src->lines[src->line_count++] = src->text + i;
        }
    return true;
}

void source_free(Source *src)
{
    free(src->text);
    free(src->lines);
    *src = (Source){0};
}

const char *source_line(const Source *src, size_t line, size_t *len)
{
    const char *start = src->lines[line - 1];
    const char *end = line < src->line_count ? src->lines[line] - 1 : src->text + src->len;

    if (end > start && end[-1] == '\r')
        end--;
    *len = (size_t)(end - start);
    return start;
}

const char *span_text(Span at)
{
    return at.src->lines[at.line - 1] + at.col;
}

bool span_is(Span at, const char *text)
{
    return strlen(text) == at.len && memcmp(span_text(at), text, at.len) == 0;
}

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

void diag_end(Diag *d)
{
    if (!d->open)
        return;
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
    fprintf(stderr, "%*s%s-->%s %s:%zu:%zu\n", d->gutter, "", blue, reset, at.src->path, at.line,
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

    str_add(&saved, "%s:%zu: %s: %s", at.src->path, at.line, code, message.text);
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

void diag_help(Diag *d, const char *fmt, ...)
{
    va_list ap;

    va_start(ap, fmt);
    footer(d, "help", fmt, ap);
    va_end(ap);
}

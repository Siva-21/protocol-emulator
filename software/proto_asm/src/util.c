#include "util.h"

#include <ctype.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void *xrealloc(void *p, size_t size)
{
    p = realloc(p, size ? size : 1);
    if (!p) {
        fputs("error: out of memory\n", stderr);
        exit(1);
    }
    return p;
}

void str_vadd(StrBuf *s, const char *fmt, va_list ap)
{
    va_list again;

    va_copy(again, ap);
    size_t need = (size_t)vsnprintf(NULL, 0, fmt, ap);
    if (s->len + need + 1 > s->cap) {
        s->cap = 2 * (s->len + need + 1);
        s->text = xrealloc(s->text, s->cap);
    }
    vsnprintf(s->text + s->len, need + 1, fmt, again);
    s->len += need;
    va_end(again);
}

void str_add(StrBuf *s, const char *fmt, ...)
{
    va_list ap;

    va_start(ap, fmt);
    str_vadd(s, fmt, ap);
    va_end(ap);
}

void str_add_json(StrBuf *s, const char *text)
{
    str_add(s, "\"");
    for (const unsigned char *c = (const unsigned char *)text; *c; c++) {
        if (*c == '"' || *c == '\\')
            str_add(s, "\\%c", *c);
        else if (*c < 0x20)
            str_add(s, "\\u%04x", *c);
        else
            str_add(s, "%c", *c);
    }
    str_add(s, "\"");
}

void str_free(StrBuf *s)
{
    free(s->text);
    *s = (StrBuf){0};
}

uint8_t *read_file(const char *path, size_t *len)
{
    FILE *f = fopen(path, "rb");
    if (!f)
        return NULL;

    uint8_t *buf = NULL;
    size_t size = 0, used = 0, got;
    do {
        if (size - used < 2) {
            size = size ? 2 * size : 4096;
            buf = xrealloc(buf, size);
        }
        got = fread(buf + used, 1, size - used - 1, f);
        used += got;
    } while (got > 0);

    if (ferror(f)) {
        int saved = errno;
        free(buf);
        fclose(f);
        errno = saved;
        return NULL;
    }
    fclose(f);
    buf[used] = '\0';
    *len = used;
    return buf;
}

// Number of single-letter edits between two words, ignoring case. Swapping two
// neighbouring letters counts as one edit.
static size_t edit_distance(const char *a, size_t alen, const char *b, size_t blen)
{
    enum { MAX = 32 };
    size_t d[MAX + 1][MAX + 1];

    if (alen > MAX || blen > MAX)
        return MAX;
    for (size_t i = 0; i <= alen; i++)
        for (size_t j = 0; j <= blen; j++) {
            if (i == 0 || j == 0) {
                d[i][j] = i + j;
                continue;
            }
            int ca = toupper((unsigned char)a[i - 1]), cb = toupper((unsigned char)b[j - 1]);
            size_t best = d[i - 1][j - 1] + (ca != cb);
            if (d[i - 1][j] + 1 < best)
                best = d[i - 1][j] + 1;
            if (d[i][j - 1] + 1 < best)
                best = d[i][j - 1] + 1;
            if (i > 1 && j > 1 && ca == toupper((unsigned char)b[j - 2]) &&
                cb == toupper((unsigned char)a[i - 2]) && d[i - 2][j - 2] + 1 < best)
                best = d[i - 2][j - 2] + 1;
            d[i][j] = best;
        }
    return d[alen][blen];
}

const char *closest_name(const char *word, size_t len, const char *const *names, size_t count)
{
    const char *best = NULL;
    size_t best_distance = len <= 2 ? 1 : len <= 4 ? 2 : 3;   // one more than allowed

    for (size_t i = 0; i < count; i++) {
        size_t distance = edit_distance(word, len, names[i], strlen(names[i]));
        if (distance < best_distance) {
            best = names[i];
            best_distance = distance;
        }
    }
    return best;
}

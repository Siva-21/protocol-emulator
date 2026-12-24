#ifndef UTIL_H
#define UTIL_H

#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>

#define COUNT(array) (sizeof(array) / sizeof *(array))

// realloc that ends the program when out of memory.
void *xrealloc(void *p, size_t size);

// Growing text buffer. An empty one is all zeros.
typedef struct {
    char  *text;
    size_t len, cap;
} StrBuf;

void str_add(StrBuf *s, const char *fmt, ...) __attribute__((format(printf, 2, 3)));
void str_vadd(StrBuf *s, const char *fmt, va_list ap);
void str_add_json(StrBuf *s, const char *text);     // as a quoted JSON string
void str_free(StrBuf *s);

// Whole file, with a '\0' added after the last byte. NULL with errno set on failure.
uint8_t *read_file(const char *path, size_t *len);

// The name in `names` closest to the `len` characters at `word`, or NULL if
// none is close enough to be a likely spelling mistake.
const char *closest_name(const char *word, size_t len, const char *const *names, size_t count);

#endif

#include "source.h"

#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#include "util.h"

bool source_file_load(SourceFile *file, const char *path)
{
    struct stat st;

    *file = (SourceFile){0};
    if (stat(path, &st) != 0)
        return false;
    file->text = (char *)read_file(path, &file->len);
    if (!file->text)
        return false;
    file->path = strcpy(xrealloc(NULL, strlen(path) + 1), path);
    file->dev = st.st_dev;
    file->ino = st.st_ino;

    size_t start = 0;
    if (file->len >= 3 && memcmp(file->text, "\xEF\xBB\xBF", 3) == 0)
        start = 3;              // byte order mark added by some editors
    for (size_t i = start; i <= file->len; i++)
        if (i == start || file->text[i - 1] == '\n') {
            if (file->line_count % 256 == 0)
                file->lines = xrealloc(file->lines, (file->line_count + 256) * sizeof *file->lines);
            file->lines[file->line_count++] = file->text + i;
        }
    return true;
}

void source_file_free(SourceFile *file)
{
    free(file->path);
    free(file->text);
    free(file->lines);
    *file = (SourceFile){0};
}

const char *source_line(const Source *src, size_t line, size_t *len)
{
    const SourceFile *file = src->file;
    const char *start = file->lines[line - 1];
    const char *end = line < file->line_count ? file->lines[line] - 1 : file->text + file->len;

    if (end > start && end[-1] == '\r')
        end--;
    *len = (size_t)(end - start);
    return start;
}

const char *span_text(Span at)
{
    return at.src->file->lines[at.line - 1] + at.col;
}

bool span_is(Span at, const char *text)
{
    return strlen(text) == at.len && memcmp(span_text(at), text, at.len) == 0;
}

static void add_includes(StrBuf *s, const Source *src)
{
    for (const char *before = ""; src->from.line; src = src->from.src, before = ", included from ")
        str_add(s, "%s%s:%zu", before, src->from.src->file->path, src->from.line);
}

const char *span_place(Span at, Span here)
{
    static StrBuf text;

    text.len = 0;
    str_add(&text, "line %zu", at.line);
    if (at.src != here.src) {
        str_add(&text, " of %s", at.src->file->path);
        if (at.src->from.line && at.src->file->uses > 1) {
            str_add(&text, ", included from ");
            add_includes(&text, at.src);
        }
    }
    return text.text;
}

const char *source_included_from(const Source *src)
{
    static StrBuf text;

    text.len = 0;
    str_add(&text, "%s", "");
    add_includes(&text, src);
    return text.text;
}

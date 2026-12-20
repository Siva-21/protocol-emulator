#include "reader.h"

#include <errno.h>
#include <stdlib.h>
#include <string.h>

#include "lex.h"
#include "util.h"

const char *const CORE_NAMES[CORE_COUNT] = { "main", "sc0", "sc1", "sc2", "sc3" };

typedef struct {
    Program *prog;
    Diag    *d;
    int      core;              // the one being read, or NO_CORE or SKIP
    bool     reported;          // the error about lines outside a core
} Reader;

enum { NO_CORE = -1, SKIP = -2 };       // SKIP: after a `.core` with an error

// The file at `path`, read only if it was not read before. NULL with errno set.
static SourceFile *get_file(Program *prog, const char *path)
{
    SourceFile *file = xrealloc(NULL, sizeof *file);

    if (!source_file_load(file, path)) {
        int saved = errno;
        source_file_free(file);
        free(file);
        errno = saved;
        return NULL;
    }
    for (size_t i = 0; i < prog->file_count; i++)
        if (prog->files[i]->dev == file->dev && prog->files[i]->ino == file->ino) {
            source_file_free(file);
            free(file);
            return prog->files[i];
        }
    file->index = (int)prog->file_count;
    prog->files = xrealloc(prog->files, (prog->file_count + 1) * sizeof *prog->files);
    return prog->files[prog->file_count++] = file;
}

static const Source *add_source(Program *prog, SourceFile *file, Span from, const char *core)
{
    Source *src = xrealloc(NULL, sizeof *src);

    *src = (Source){ .file = file, .from = from, .core = core };
    file->uses++;
    prog->sources = xrealloc(prog->sources, (prog->source_count + 1) * sizeof *prog->sources);
    return prog->sources[prog->source_count++] = src;
}

static void unexpected(Reader *r, const Token *tok, const char *expected, const char *example)
{
    diag_error(r->d, "E0101", tok->at, "expected %s, found %s", expected, token_text(tok));
    diag_help(r->d, "write it as `%s`", example);
}

static void read_core(Reader *r, Lexer *lx)
{
    Program *prog = r->prog;
    Token name = lx->tok;

    r->core = SKIP;
    if (name.kind != TOK_WORD) {
        unexpected(r, &name, "the name of a core after `.core`", ".core sc0");
        return;
    }
    int core = 0;
    while (core < CORE_COUNT && !span_is(name.at, CORE_NAMES[core]))
        core++;
    if (core == CORE_COUNT) {
        diag_error(r->d, "E0109", name.at, "there is no core called `%.*s`", SPAN(name.at));
        diag_help(r->d, "the cores are main, sc0, sc1, sc2 and sc3");
        return;
    }
    lex_next(lx);
    if (lx->tok.kind != TOK_END) {
        unexpected(r, &lx->tok, "the end of the line", ".core sc0");
        return;
    }
    if (core == CORE_MAIN) {
        diag_error(r->d, "E0112", name.at, "the main core is not supported yet");
        diag_note(r->d, "this version assembles the sub-cores sc0 to sc3");
        return;
    }
    if (prog->cores[core].at.line) {
        diag_error(r->d, "E0113", name.at, "`.core %s` is given twice", CORE_NAMES[core]);
        diag_note(r->d, "the first one is on %s", span_place(prog->cores[core].at, name.at));
        diag_help(r->d, "put everything for `%s` under one `.core`", CORE_NAMES[core]);
        return;
    }
    prog->cores[core].at = name.at;
    r->core = core;
}

static void read_source(Reader *r, const Source *src);

// Returns false after an error.
static bool read_include(Reader *r, Lexer *lx)
{
    static const char EXAMPLE[] = ".include \"uart_tx.s\"";
    Token name = lx->tok;

    if (name.kind != TOK_STRING || name.at.len == 2) {
        unexpected(r, &name, "a file name in quotes after `.include`", EXAMPLE);
        return false;
    }
    lex_next(lx);
    if (lx->tok.kind != TOK_END) {
        unexpected(r, &lx->tok, "the end of the line", EXAMPLE);
        return false;
    }

    // Relative to the folder of the file with the `.include`
    const char *written = span_text(name.at) + 1, *parent = name.at.src->file->path;
    const char *slash = strrchr(parent, '/');
    StrBuf path = {0};
    if (*written != '/' && slash)
        str_add(&path, "%.*s", (int)(slash + 1 - parent), parent);
    str_add(&path, "%.*s", (int)name.at.len - 2, written);

    SourceFile *file = get_file(r->prog, path.text);
    if (!file) {
        diag_error(r->d, "E0504", name.at, "cannot read `%s`: %s", path.text, strerror(errno));
        diag_help(r->d, "the path starts from the folder of the file with this `.include`");
    }
    str_free(&path);
    if (!file)
        return false;

    for (const Source *s = name.at.src; s; s = s->from.src)
        if (s->file == file) {
            diag_error(r->d, "E0505", name.at, "`%s` includes itself", file->path);
            if (s != name.at.src)
                diag_note(r->d, "`%s` is included from %s", name.at.src->file->path,
                          source_included_from(name.at.src));
            diag_help(r->d, "remove this `.include`");
            return false;
        }
    read_source(r, add_source(r->prog, file, name.at, r->prog->whole_chip ? CORE_NAMES[r->core] : NULL));
    return true;
}

static void add_line(CoreSource *core, const Source *src, size_t line)
{
    if (core->count % 64 == 0)
        core->lines = xrealloc(core->lines, (core->count + 64) * sizeof *core->lines);
    core->lines[core->count++] = (SourceLine){ src, line };
}

static void read_source(Reader *r, const Source *src)
{
    Program *prog = r->prog;

    for (size_t line = 1; line <= src->file->line_count; line++) {
        Lexer lx;
        lex_start(&lx, src, line);
        Span at = lx.tok.at;
        if (lx.tok.kind == TOK_END)
            continue;

        if (span_is(at, ".core")) {
            if (src->from.line) {
                diag_error(r->d, "E0502", at, "`.core` in an included file");
                diag_note(r->d, "this file is included from %s", source_included_from(src));
                diag_help(r->d, "only the top file chooses the core: move this line there");
            } else if (!prog->whole_chip) {
                diag_error(r->d, "E0503", at, "`.core` cannot be used with `--core`");
                diag_help(r->d, "leave out `--core %s` to assemble the whole file", CORE_NAMES[r->core]);
            } else {
                lex_next(&lx);
                read_core(r, &lx);
                continue;
            }
            prog->cores[r->core].incomplete = true;
            return;
        }
        if (r->core == NO_CORE && !r->reported) {
            diag_error(r->d, "E0501", at, "this line belongs to no core");
            diag_help(r->d, "add a line such as `.core sc0` above it");
            diag_help(r->d, "or, if the file is a program for one core, add `--core sc0` to the command");
            r->reported = true;
        }
        if (r->core < 0)
            continue;

        if (span_is(at, ".include")) {
            lex_next(&lx);
            if (!read_include(r, &lx))
                prog->cores[r->core].incomplete = true;
        } else {
            add_line(&prog->cores[r->core], src, line);
        }
    }
}

bool program_read(Program *prog, const char *path, int core, Diag *d)
{
    Reader r = { .prog = prog, .d = d, .core = core < 0 ? NO_CORE : core };

    *prog = (Program){ .whole_chip = core < 0 };
    SourceFile *file = get_file(prog, path);
    if (!file)
        return false;

    const Source *top = add_source(prog, file, (Span){0}, NULL);
    Span start = { top, 1, 0, 0 };
    if (core >= 0)
        prog->cores[core].at = start;
    read_source(&r, top);

    bool any = d->errors > 0;
    for (int i = 0; i < CORE_COUNT; i++)
        any |= prog->cores[i].at.line > 0;
    if (!any) {
        diag_error(d, "E0501", start, "the file has no `.core`");
        diag_help(d, "start the program of each core with a line such as `.core sc0`");
    }
    return true;
}

void program_free(Program *prog)
{
    for (size_t i = 0; i < prog->file_count; i++) {
        source_file_free(prog->files[i]);
        free(prog->files[i]);
    }
    for (size_t i = 0; i < prog->source_count; i++)
        free(prog->sources[i]);
    for (int i = 0; i < CORE_COUNT; i++)
        free(prog->cores[i].lines);
    free(prog->files);
    free(prog->sources);
    *prog = (Program){0};
}

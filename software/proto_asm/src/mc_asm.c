// Main-core source -> McProgram (assembler_design.md §3.7).
//
// Two passes over the lines. The first checks the syntax, gives every label its
// address and collects the `.equ` names: the size of each line never depends on a
// value. The second computes the values and the words; it only runs if the first
// found no errors.

#include "mc_asm.h"

#include <ctype.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include "lex.h"
#include "util.h"

typedef enum {
    F_ALU,          // ADD rd, rs, rt
    F_IMM_S,        // ADDI rd, rs, -32..31
    F_IMM_U,        // ANDI rd, rs, 0..63
    F_SHI,          // SHI rd, rs, SRL 4
    F_MEM,          // LD rd, [rs+0..63]
    F_BRANCH,       // BEQ rd, rs, label
    F_LI,           // LI rd, -256..255
    F_LIH,          // LIH rd, 0..255
    F_JUMP,         // JMP label
    F_JR,           // JR rs
    F_WAIT,         // WAIT rd, rs
    F_NONE,         // HALT
    F_LA,           // LA rd, any 16-bit value: LI + LIH
} Form;

static const struct {
    const char *name;
    Form        form;
    uint16_t    code;
} INSTRUCTIONS[] = {
    { "ADD",  F_ALU,    0x0000 }, { "SUB",  F_ALU,    0x0001 }, { "AND",  F_ALU,    0x0002 },
    { "OR",   F_ALU,    0x0003 }, { "XOR",  F_ALU,    0x0004 }, { "SLL",  F_ALU,    0x0005 },
    { "SRL",  F_ALU,    0x0006 }, { "SRA",  F_ALU,    0x0007 },
    { "ADDI", F_IMM_S,  0x1000 }, { "SHI",  F_SHI,    0x2000 }, { "ANDI", F_IMM_U,  0x3000 },
    { "LD",   F_MEM,    0x4000 }, { "ST",   F_MEM,    0x5000 },
    { "BEQ",  F_BRANCH, 0x6000 }, { "BNE",  F_BRANCH, 0x7000 },
    { "LI",   F_LI,     0x8000 }, { "LIH",  F_LIH,    0x9000 },
    { "JMP",  F_JUMP,   0xA000 }, { "JAL",  F_JUMP,   0xB000 },
    { "JR",   F_JR,     0xC000 }, { "WAIT", F_WAIT,   0xC001 }, { "HALT", F_NONE,   0xC002 },
    { "IRQ",  F_NONE,   0xC003 }, { "NOP",  F_NONE,   0xC004 },
    { "BLTU", F_BRANCH, 0xD000 }, { "LDB",  F_MEM,    0xE000 }, { "STB",  F_MEM,    0xF000 },
    { "LA",   F_LA,     0 },
};
enum { INSTRUCTION_COUNT = sizeof INSTRUCTIONS / sizeof *INSTRUCTIONS };

static const char *const SHIFTS[] = { "SLL", "SRL", "SRA" };    // SHI type 0, 1, 2
static const char *const DIRECTIVES[] = { ".equ", ".word", ".byte" };

// Values are computed with this much room, so that `*` cannot overflow
#define VALUE_LIMIT 0x7FFFFFFFLL

typedef struct {
    McProgram *prog;
    const McSubCores *subcores;
    Diag      *d;
    Lexer      lx;
    bool       second;          // the second pass: compute values and words
    int        pc;              // address of the line being read
    int        errors_before;   // in other cores
} Parser;

// A value as written: where, and (second pass) what it is.
typedef struct {
    Span    at;
    bool    known;              // false in the first pass, or after an error
    int64_t number;
} Value;

// ---- Tokens

static bool is_punct(const Parser *p, char c)
{
    return p->lx.tok.kind == TOK_PUNCT && p->lx.tok.punct == c;
}

static bool accept_punct(Parser *p, char c)
{
    if (!is_punct(p, c))
        return false;
    lex_next(&p->lx);
    return true;
}

static bool unexpected(Parser *p, const char *expected)
{
    diag_error(p->d, "E0101", p->lx.tok.at, "expected %s, found %s", expected, token_text(&p->lx.tok));
    return false;
}

static bool expect_punct(Parser *p, char c, const char *expected)
{
    return accept_punct(p, c) || unexpected(p, expected);
}

static bool expect_end(Parser *p)
{
    return p->lx.tok.kind == TOK_END || unexpected(p, "the end of the line");
}

static Span join(Span from, Span to)
{
    return (Span){ from.src, from.line, from.col, to.col + to.len - from.col };
}

static bool span_is_nocase(Span at, const char *text)
{
    return strlen(text) == at.len && strncasecmp(span_text(at), text, at.len) == 0;
}

// r0-r7, in either case. -1 if `at` is not a register.
static int register_number(Span at)
{
    const char *t = span_text(at);

    return at.len == 2 && (t[0] == 'r' || t[0] == 'R') && t[1] >= '0' && t[1] <= '7' ? t[1] - '0' : -1;
}

static bool is_name(Span at)
{
    char first = *span_text(at);

    return !(first >= '0' && first <= '9') && !memchr(span_text(at), '.', at.len);
}

// ---- Symbols

static McSymbol *find_symbol(const McProgram *prog, Span name)
{
    for (size_t i = 0; i < prog->symbol_count; i++) {
        Span at = prog->symbols[i].name;
        if (at.len == name.len && memcmp(span_text(at), span_text(name), at.len) == 0)
            return &prog->symbols[i];
    }
    return NULL;
}

// First pass: a new label or `.equ` name. False after an error.
static bool add_symbol(Parser *p, Span name, bool label)
{
    McProgram *prog = p->prog;
    const char *what = label ? "label" : "name";

    if (!is_name(name)) {
        diag_error(p->d, "E0101", name, "`%.*s` is not a valid %s", SPAN(name), what);
        diag_help(p->d, "a %s starts with a letter or `_` and has only letters, digits and `_`", what);
        return false;
    }
    if (register_number(name) >= 0) {
        diag_error(p->d, "E0101", name, "`%.*s` is a register, not a valid %s", SPAN(name), what);
        diag_help(p->d, "choose another name");
        return false;
    }
    const McSymbol *earlier = find_symbol(prog, name);
    if (earlier) {
        diag_error(p->d, "E0106", name, "`%.*s` is defined twice", SPAN(name));
        diag_note(p->d, "the first one is on %s", span_place(earlier->name, name));
        return false;
    }
    if (prog->symbol_count % 32 == 0)
        prog->symbols = xrealloc(prog->symbols, (prog->symbol_count + 32) * sizeof *prog->symbols);
    prog->symbols[prog->symbol_count++] = (McSymbol){ .name = name, .label = label, .number = p->pc };
    return true;
}

static void suggest_symbol(Parser *p, Span name)
{
    const McProgram *prog = p->prog;
    const char **names = xrealloc(NULL, (prog->symbol_count + 1) * sizeof *names);

    for (size_t i = 0; i < prog->symbol_count; i++)
        names[i] = strndup(span_text(prog->symbols[i].name), prog->symbols[i].name.len);
    const char *best = closest_name(span_text(name), name.len, names, prog->symbol_count);
    if (best)
        diag_help(p->d, "did you mean `%s`?", best);
    else
        diag_help(p->d, "add a label `%.*s:` or a line `.equ %.*s, value`", SPAN(name), SPAN(name));
    for (size_t i = 0; i < prog->symbol_count; i++)
        free((char *)names[i]);
    free(names);
}

// ---- Values

static bool read_value(Parser *p, Value *v);
static bool equ_value(Parser *p, McSymbol *sym, Span used_at);

static bool read_number(Parser *p, Span at, int64_t *number)
{
    char text[24];
    size_t len = at.len < sizeof text - 1 ? at.len : sizeof text - 1;
    memcpy(text, span_text(at), len);
    text[len] = '\0';

    bool hex = text[0] == '0' && (text[1] == 'x' || text[1] == 'X');
    char *end;
    unsigned long long n = strtoull(hex ? text + 2 : text, &end, hex ? 16 : 10);
    if (*end || (hex && !text[2]) || text[hex ? 2 : 0] == '-' || text[hex ? 2 : 0] == '+') {
        diag_error(p->d, "E0109", at, "`%.*s` is not a number", SPAN(at));
        diag_help(p->d, "write a decimal number such as 433, or a hexadecimal one such as 0x1B1");
        return false;
    }
    if (len < at.len || n > VALUE_LIMIT) {
        diag_error(p->d, "E0110", at, "`%.*s` is too large", SPAN(at));
        diag_label(p->d, "values are 16 bits");
        return false;
    }
    *number = (int64_t)n;
    return true;
}

static bool read_char(Parser *p, Span at, int64_t *number)
{
    static const char ESCAPES[] = "n\nr\rt\t00\\\\''";
    const char *t = span_text(at);

    if (at.len == 3 && t[1] >= ' ' && t[1] <= '~' && t[1] != '\\') {
        *number = t[1];
        return true;
    }
    for (int i = 0; at.len == 4 && ESCAPES[i]; i += 2)
        if (t[2] == ESCAPES[i]) {
            *number = ESCAPES[i + 1] == '0' ? 0 : ESCAPES[i + 1];
            return true;
        }
    diag_error(p->d, "E0109", at, "`%.*s` is not a character", SPAN(at));
    diag_help(p->d, "write one ASCII character such as 'A', or one of '\\n' '\\r' '\\t' '\\0' '\\\\' '\\''");
    return false;
}

// `sc0.FERR`: the state number of label FERR on sc0 (assembler_design.md §3.3)
static bool subcore_label(Parser *p, Span at, int64_t *number)
{
    const char *dot = memchr(span_text(at), '.', at.len);
    Span core = { at.src, at.line, at.col, (size_t)(dot - span_text(at)) };
    Span label = { at.src, at.line, core.col + core.len + 1, at.len - core.len - 1 };
    int sc = 0;

    while (sc < SC_COUNT && !span_is(core, CORE_NAMES[CORE_SC0 + sc]))
        sc++;
    if (sc == SC_COUNT || !is_name(label) || !label.len) {
        diag_error(p->d, "E0109", at, "`%.*s` is not a name", SPAN(at));
        if (span_is(core, "main") && is_name(label) && label.len)
            diag_help(p->d, "the main core's own names are written without `main.`: `%.*s`", SPAN(label));
        else
            diag_help(p->d, "a sub-core label is written with its core, such as `sc0.FERR`");
        return false;
    }
    const McSubCores *subs = p->subcores;
    if (subs->broken[sc])
        return false;                   // its own errors are reported
    const ScProgram *prog = subs->programs[sc];
    if (!subs->in_source[sc] || !prog) {
        diag_error(p->d, "E0605", core, "`sc%d` is not in this run", sc);
        diag_note(p->d, "`sc%d.%.*s` is the number of a state of `sc%d`; the assembler needs its program", sc,
                  SPAN(label), sc);
        if (subs->whole_chip)
            diag_help(p->d, "add `.core sc%d` with its program to this file", sc);
        else
            diag_help(p->d, "assemble the whole chip: leave out `--core main` and put the cores in one file "
                      "with `.core main` and `.core sc%d`", sc);
        return false;
    }

    const char **names = xrealloc(NULL, (prog->state_count + 1) * sizeof *names);
    bool found = false;
    for (size_t i = 0; i < prog->state_count; i++) {
        Span state = prog->states[i].label;
        names[i] = strndup(span_text(state), state.len);
        if (!found && state.len == label.len && memcmp(span_text(state), span_text(label), state.len) == 0) {
            *number = prog->base + (int)i;
            found = true;
        }
    }
    if (!found) {
        const char *best = closest_name(span_text(label), label.len, names, prog->state_count);
        diag_error(p->d, "E0105", label, "`sc%d` has no state called `%.*s`", sc, SPAN(label));
        if (best)
            diag_help(p->d, "did you mean `sc%d.%s`?", sc, best);
        else
            diag_note(p->d, "the program of `sc%d` starts on %s", sc, span_place(prog->at, at));
    }
    for (size_t i = 0; i < prog->state_count; i++)
        free((char *)names[i]);
    free(names);
    return found;
}

// The value of a name, in the second pass.
static bool name_value(Parser *p, Span at, int64_t *number)
{
    if (memchr(span_text(at), '.', at.len))
        return subcore_label(p, at, number);
    if (register_number(at) >= 0) {
        diag_error(p->d, "E0109", at, "`%.*s` is a register, but a value is needed here", SPAN(at));
        return false;
    }
    McSymbol *sym = find_symbol(p->prog, at);
    if (!sym) {
        diag_error(p->d, "E0105", at, "there is nothing called `%.*s`", SPAN(at));
        suggest_symbol(p, at);
        return false;
    }
    if (!sym->label && !equ_value(p, sym, at))
        return false;
    *number = sym->number;
    return true;
}

// '-' factor | number | character | name
static bool read_factor(Parser *p, Value *v)
{
    Token tok = p->lx.tok;

    if (accept_punct(p, '-')) {
        if (!read_factor(p, v))
            return false;
        v->at = join(tok.at, v->at);
        v->number = -v->number;
        return true;
    }
    if (tok.kind != TOK_WORD && tok.kind != TOK_CHAR)
        return unexpected(p, "a value");
    lex_next(&p->lx);
    *v = (Value){ .at = tok.at };
    if (!p->second)
        return true;
    char first = *span_text(tok.at);
    if (tok.kind == TOK_CHAR)
        v->known = read_char(p, tok.at, &v->number);
    else if (first >= '0' && first <= '9')
        v->known = read_number(p, tok.at, &v->number);
    else
        v->known = name_value(p, tok.at, &v->number);
    return true;
}

static void combine(Parser *p, Value *v, char op, const Value *right)
{
    v->at = join(v->at, right->at);
    if (!v->known || !right->known) {
        v->known = false;
        return;
    }
    v->number = op == '+' ? v->number + right->number
              : op == '-' ? v->number - right->number : v->number * right->number;
    if (v->number > VALUE_LIMIT || v->number < -VALUE_LIMIT) {
        diag_error(p->d, "E0110", v->at, "this value is too large");
        diag_label(p->d, "values are 16 bits");
        v->known = false;
    }
}

// factor { '*' factor }
static bool read_term(Parser *p, Value *v)
{
    if (!read_factor(p, v))
        return false;
    while (accept_punct(p, '*')) {
        Value right;
        if (!read_factor(p, &right))
            return false;
        combine(p, v, '*', &right);
    }
    return true;
}

// term { ('+' | '-') term }. False only for a syntax error; in the second pass,
// v->known is false if the value could not be computed (the error is reported).
static bool read_value(Parser *p, Value *v)
{
    if (!read_term(p, v))
        return false;
    for (;;) {
        char op = p->lx.tok.punct;
        if (!accept_punct(p, '+') && !accept_punct(p, '-'))
            return true;
        Value right;
        if (!read_term(p, &right))
            return false;
        combine(p, v, op, &right);
    }
}

// The value of an `.equ`, computed the first time it is needed.
static bool equ_value(Parser *p, McSymbol *sym, Span used_at)
{
    if (sym->state == MC_DONE)
        return true;
    if (sym->state == MC_FAILED)
        return false;
    if (sym->state == MC_BUSY) {
        diag_error(p->d, "E0604", used_at, "`%.*s` is defined in terms of itself", SPAN(sym->name));
        if (used_at.line != sym->name.line || used_at.src != sym->name.src)
            diag_note(p->d, "`.equ %.*s` is on %s", SPAN(sym->name), span_place(sym->name, used_at));
        sym->state = MC_FAILED;
        return false;
    }

    Lexer saved = p->lx;
    Value v = {0};
    sym->state = MC_BUSY;
    p->lx = (Lexer){ .src = sym->value.src, .line = sym->value.line, .col = sym->value.col };
    lex_next(&p->lx);
    bool ok = read_value(p, &v) && v.known;     // the syntax was checked in the first pass
    p->lx = saved;
    if (sym->state == MC_FAILED)                // a loop through it was reported
        return false;
    if (ok && (v.number < -0x8000 || v.number > 0xFFFF)) {
        diag_error(p->d, "E0110", v.at, "`%.*s` does not fit in 16 bits", SPAN(sym->name));
        diag_label(p->d, "this is %lld; it must be -32768 to 65535", (long long)v.number);
        ok = false;
    }
    sym->state = ok ? MC_DONE : MC_FAILED;
    sym->number = (int32_t)v.number;
    return ok;
}

// Second pass: the value must be `min` to `max`. False if it is not, or is not known.
static bool fits(Parser *p, const Value *v, int64_t min, int64_t max, Span instruction, const char *help)
{
    if (!v->known)
        return false;
    if (v->number >= min && v->number <= max)
        return true;
    diag_error(p->d, "E0110", v->at, "the value does not fit in `%.*s`", SPAN(instruction));
    diag_label(p->d, "this is %lld; `%.*s` takes %lld to %lld", (long long)v->number, SPAN(instruction),
               (long long)min, (long long)max);
    if (help)
        diag_help(p->d, "%s", help);
    return false;
}

// ---- Operands

static bool read_register(Parser *p, int *r)
{
    if (p->lx.tok.kind == TOK_WORD && (*r = register_number(p->lx.tok.at)) >= 0) {
        lex_next(&p->lx);
        return true;
    }
    diag_error(p->d, "E0602", p->lx.tok.at, "expected a register, found %s", token_text(&p->lx.tok));
    diag_help(p->d, "the registers are r0 to r7; r0 is always 0");
    return false;
}

static bool read_comma(Parser *p)
{
    return expect_punct(p, ',', "`,`");
}

// rd, rs  (and the comma after it if `more`)
static bool read_two_registers(Parser *p, int *rd, int *rs, bool more)
{
    return read_register(p, rd) && read_comma(p) && read_register(p, rs) && (!more || read_comma(p));
}

static void emit(Parser *p, int word)
{
    if (p->pc < MC_WORDS)
        p->prog->words[p->pc] = (uint16_t)word;
    p->pc++;
}

// One instruction. In the first pass only its syntax is read.
static void parse_instruction(Parser *p, int index, Span name)
{
    static const char *const LI_HELP = "use `LA` to load any 16-bit value";
    static const char *const OFFSET_HELP = "add the rest to the register first, e.g. with `ADDI`";
    Form form = INSTRUCTIONS[index].form;
    int code = INSTRUCTIONS[index].code, rd = 0, rs = 0, rt = 0;
    Value v = {0};
    bool ok = false;

    switch (form) {
    case F_ALU:
        ok = read_two_registers(p, &rd, &rs, true) && read_register(p, &rt);
        break;
    case F_IMM_S: case F_IMM_U: case F_BRANCH:
        ok = read_two_registers(p, &rd, &rs, true) && read_value(p, &v);
        break;
    case F_SHI: {
        ok = read_two_registers(p, &rd, &rs, true);
        Span type = p->lx.tok.at;
        if (!ok)
            break;
        if (p->lx.tok.kind != TOK_WORD || !(span_is_nocase(type, "SLL") || span_is_nocase(type, "SRL") ||
                                           span_is_nocase(type, "SRA"))) {
            diag_error(p->d, "E0101", type, "expected `SLL`, `SRL` or `SRA`, found %s", token_text(&p->lx.tok));
            diag_help(p->d, "write it as `SHI r1, r2, SRL 4`");
            ok = false;
            break;
        }
        for (int t = 0; t < 3; t++)
            if (span_is_nocase(type, SHIFTS[t]))
                code |= t << 4;
        lex_next(&p->lx);
        ok = read_value(p, &v);
        break;
    }
    case F_MEM:
        ok = read_register(p, &rd) && read_comma(p) && expect_punct(p, '[', "`[`") && read_register(p, &rs);
        if (ok && accept_punct(p, '+'))
            ok = read_value(p, &v);
        else
            v = (Value){ .known = true };       // [rs] is [rs+0]
        ok = ok && expect_punct(p, ']', "`+` or `]`");
        break;
    case F_LI: case F_LIH: case F_LA:
        ok = read_register(p, &rd) && read_comma(p) && read_value(p, &v);
        break;
    case F_JUMP:
        ok = read_value(p, &v);
        break;
    case F_JR:
        ok = read_register(p, &rs);
        break;
    case F_WAIT:
        ok = read_two_registers(p, &rd, &rs, false);
        break;
    case F_NONE:
        ok = true;
        break;
    }
    if (!ok || !expect_end(p))
        return;
    if (!p->second) {
        p->pc += form == F_LA ? 2 : 1;
        return;
    }

    int next = p->pc + 1;
    code |= rd << 9 | rs << 6;
    switch (form) {
    case F_ALU:
        code |= rt << 3;
        break;
    case F_IMM_S:
        ok = fits(p, &v, -32, 31, name, NULL);
        code |= (int)(v.number & 63);
        break;
    case F_IMM_U:
        ok = fits(p, &v, 0, 63, name, NULL);
        code |= (int)(v.number & 63);
        break;
    case F_SHI:
        ok = fits(p, &v, 0, 15, name, NULL);
        code |= (int)(v.number & 15);
        break;
    case F_MEM:
        ok = fits(p, &v, 0, 63, name, OFFSET_HELP);
        code |= (int)(v.number & 63);
        break;
    case F_BRANCH: {
        ok = v.known;
        int64_t offset = v.number - next;
        if (ok && (offset < -32 || offset > 31)) {
            diag_error(p->d, "E0603", v.at, "too far for `%.*s`", SPAN(name));
            diag_label(p->d, "this is %lld words %s", (long long)(offset < 0 ? -offset : offset),
                       offset < 0 ? "back" : "forward");
            diag_note(p->d, "`%.*s` reaches 32 words back and 31 forward from the next instruction", SPAN(name));
            if (code >> 12 == 0x6 || code >> 12 == 0x7)
                diag_help(p->d, "use `%s` to jump over a `JMP %.*s`", code >> 12 == 0x6 ? "BNE" : "BEQ", SPAN(v.at));
            else
                diag_help(p->d, "branch to a `JMP %.*s` that is near enough", SPAN(v.at));
            ok = false;
        }
        code |= (int)(offset & 63);
        break;
    }
    case F_LI:
        ok = fits(p, &v, -256, 255, name, LI_HELP);
        code |= (int)(v.number & 511);
        break;
    case F_LIH:
        ok = fits(p, &v, 0, 255, name, NULL);
        code |= (int)(v.number & 255);
        break;
    case F_LA:
        fits(p, &v, -0x8000, 0xFFFF, name, NULL);
        emit(p, 0x8000 | rd << 9 | (int)(v.number & 255));            // LI  rd, low byte
        emit(p, 0x9000 | rd << 9 | (int)(v.number >> 8 & 255));       // LIH rd, high byte
        return;
    case F_JUMP:
        ok = fits(p, &v, 0, MC_WORDS - 1, name, NULL);
        code |= (int)((v.number - next) & 0xFFF);     // the core uses bits 8:0 (mod 512)
        break;
    case F_JR: case F_WAIT: case F_NONE:
        break;
    }
    emit(p, ok ? code : 0);     // after an error, still 1 word: the addresses that follow stay right
}

// ---- Directives

static void parse_equ(Parser *p)
{
    Span name = p->lx.tok.at;

    if (p->lx.tok.kind != TOK_WORD) {
        unexpected(p, "a name after `.equ`");
        return;
    }
    lex_next(&p->lx);
    if (!read_comma(p))
        return;
    if (p->second) {            // its value may already be known: computed when another line used it
        equ_value(p, find_symbol(p->prog, name), name);
        return;
    }
    Span value = p->lx.tok.at;
    Value v;
    if (read_value(p, &v) && expect_end(p) && add_symbol(p, name, false))
        p->prog->symbols[p->prog->symbol_count - 1].value = value;
}

// `.word` (16 bits) or `.byte` (8 bits, two to a word, low byte first)
static void parse_data(Parser *p, Span directive, bool bytes)
{
    Value values[MC_WORDS * 2 + 1];
    int count = 0;

    do {
        Value v;
        if (!read_value(p, &v))
            return;
        if (count < (int)COUNT(values))
            values[count] = v;
        count++;
    } while (accept_punct(p, ','));
    if (!expect_end(p))
        return;
    if (!p->second) {
        p->pc += bytes ? (count + 1) / 2 : count;
        return;
    }

    int stored = count < (int)COUNT(values) ? count : (int)COUNT(values);
    for (int i = 0; i < stored; i++)
        fits(p, &values[i], bytes ? -0x80 : -0x8000, bytes ? 0xFF : 0xFFFF, directive, NULL);
    for (int i = 0; i < stored; i += bytes ? 2 : 1) {
        if (!bytes)
            emit(p, (int)(values[i].number & 0xFFFF));
        else
            emit(p, (int)(values[i].number & 0xFF) | (i + 1 < stored ? (int)(values[i + 1].number & 0xFF) << 8 : 0));
    }
}

// ---- Lines

static void parse_line(Parser *p)
{
    McProgram *prog = p->prog;

    // `name:` before the instruction
    Lexer before = p->lx;
    Span at = p->lx.tok.at;
    if (p->lx.tok.kind == TOK_WORD) {
        lex_next(&p->lx);
        if (accept_punct(p, ':')) {
            if (!p->second && !add_symbol(p, at, true))
                return;
            if (p->lx.tok.kind == TOK_END)
                return;
        } else {
            p->lx = before;
        }
    }

    at = p->lx.tok.at;
    if (p->lx.tok.kind != TOK_WORD) {
        unexpected(p, "an instruction");
        return;
    }
    int start = p->pc;
    lex_next(&p->lx);
    if (*span_text(at) == '.') {
        if (span_is(at, ".equ")) {
            if (before.tok.at.col != at.col) {
                diag_error(p->d, "E0101", before.tok.at, "a `.equ` line cannot have a label");
                diag_help(p->d, "put the label on the next line");
                return;
            }
            parse_equ(p);
        } else if (span_is(at, ".word") || span_is(at, ".byte")) {
            parse_data(p, at, span_is(at, ".byte"));
        } else {
            diag_error(p->d, "E0102", at, "unknown directive `%.*s`", SPAN(at));
            const char *best = closest_name(span_text(at), at.len, DIRECTIVES, COUNT(DIRECTIVES));
            if (best)
                diag_help(p->d, "did you mean `%s`?", best);
            else
                diag_help(p->d, "the main core has `.equ`, `.word` and `.byte`");
        }
    } else {
        int index = 0;
        while (index < INSTRUCTION_COUNT && !span_is_nocase(at, INSTRUCTIONS[index].name))
            index++;
        if (index == INSTRUCTION_COUNT) {
            const char *names[INSTRUCTION_COUNT];
            char upper[8] = {0};
            for (int i = 0; i < INSTRUCTION_COUNT; i++)
                names[i] = INSTRUCTIONS[i].name;
            for (size_t i = 0; i < at.len && i < sizeof upper - 1; i++)
                upper[i] = (char)toupper((unsigned char)span_text(at)[i]);
            const char *best = at.len < sizeof upper ? closest_name(upper, at.len, names, INSTRUCTION_COUNT) : NULL;
            diag_error(p->d, "E0601", at, "unknown instruction `%.*s`", SPAN(at));
            if (best)
                diag_help(p->d, "did you mean `%s`?", best);
            else
                diag_note(p->d, "the instructions are in Appendix A of the Main Subsystem specification");
            return;
        }
        parse_instruction(p, index, at);
    }

    if (p->pc > start && !p->second) {
        if (prog->item_count % 64 == 0)
            prog->items = xrealloc(prog->items, (prog->item_count + 64) * sizeof *prog->items);
        prog->items[prog->item_count++] = (McItem){ .at = at, .address = start, .count = p->pc - start };
    }
}

static void check_size(Parser *p)
{
    const McProgram *prog = p->prog;

    if (prog->size <= MC_WORDS)
        return;
    size_t i = 0;
    while (prog->items[i].address + prog->items[i].count <= MC_WORDS)
        i++;
    diag_error(p->d, "E0305", prog->items[i].at, "too large: the main-core program has %d words, but only %d fit",
               prog->size, MC_WORDS);
    diag_label(p->d, "this goes past address %d", MC_WORDS - 1);
    diag_note(p->d, "code, data and host buffers share the %d words of SRAM", MC_WORDS);
}

void mc_assemble(McProgram *prog, const CoreSource *in, const McSubCores *subcores, Diag *d)
{
    Parser p = { .prog = prog, .subcores = subcores, .d = d, .errors_before = d->errors };

    *prog = (McProgram){ .at = in->at };
    for (p.second = false;; p.second = true) {
        p.pc = 0;
        for (size_t i = 0; i < in->count; i++) {
            lex_start(&p.lx, in->lines[i].src, in->lines[i].line);
            parse_line(&p);
        }
        if (p.second)
            break;
        prog->size = p.pc;
        check_size(&p);
        if (d->errors > p.errors_before)
            return;
    }
    if (prog->size == 0 && d->errors == p.errors_before) {
        diag_error(d, "E0302", prog->at, "the main-core program has no instructions");
        diag_help(d, "an instruction looks like `LI r1, 5`");
    }
}

void mc_free(McProgram *prog)
{
    free(prog->symbols);
    free(prog->items);
    *prog = (McProgram){0};
}

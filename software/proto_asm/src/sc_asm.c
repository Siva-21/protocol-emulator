// Sub-core source -> ScProgram: parsing and checks (assembler_design.md §4).

#include "sc_asm.h"

#include <errno.h>
#include <stdlib.h>
#include <string.h>

#include "lex.h"
#include "util.h"

// Things a program can use only after a directive has set them up
enum { USE_MATCH, USE_EXT, USE_DISP, USE_PAT, USES = USE_PAT + SC_PATTERNS };

#define MAX_DIRECTIVES 17

typedef struct {
    ScProgram *prog;
    Diag      *d;
    Lexer      lx;
    Span       directive;                           // the one being read
    const char *object;                             // what its parameters belong to: T1, .cnt
    Span       tmr_at[2], evu_at[4], shf_at[2];     // earlier directives, to find repeats
    Span       pre_at[2], pat_at[SC_PATTERNS], once_at[MAX_DIRECTIVES];
    Span       vec_label[2];
    Span       used_at[USES];                       // first use
    bool       set_up[USES];
    int        disp_targets;                        // 4 or 8
    bool       lane_set[SC_OUTPUTS];
    int        sa_lanes;
    struct {
        Span        at;
        const char *pin;
    }          names[SC_OUTPUTS + SC_EVENTS];       // every `name=` so far
    int        name_count;
    int        errors_before;                       // in other cores
} Parser;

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

// Report "expected ..., found ..." at the current token. Always returns false.
static bool unexpected(Parser *p, const char *expected)
{
    diag_error(p->d, "E0101", p->lx.tok.at, "expected %s, found %s", expected, token_text(&p->lx.tok));
    return false;
}

static bool expect_punct(Parser *p, char c, const char *expected)
{
    return accept_punct(p, c) || unexpected(p, expected);
}

static bool expect_word(Parser *p, const char *expected, Span *at)
{
    if (p->lx.tok.kind != TOK_WORD)
        return unexpected(p, expected);
    *at = p->lx.tok.at;
    lex_next(&p->lx);
    return true;
}

static bool expect_end(Parser *p)
{
    return p->lx.tok.kind == TOK_END || unexpected(p, "the end of the line");
}

static bool is_label(Span at)
{
    char first = *span_text(at);

    return !(first >= '0' && first <= '9') && !memchr(span_text(at), '.', at.len);
}

static bool expect_label(Parser *p, const char *expected, Span *at)
{
    if (!expect_word(p, expected, at))
        return false;
    if (is_label(*at))
        return true;
    diag_error(p->d, "E0101", *at, "`%.*s` is not a valid label", SPAN(*at));
    diag_help(p->d, "a label starts with a letter or `_` and has only letters, digits and `_`");
    return false;
}

static int find_name(Span at, const char *const *names, size_t count)
{
    for (size_t i = 0; i < count; i++)
        if (span_is(at, names[i]))
            return (int)i;
    return -1;
}

// Add "did you mean" or, if nothing is close, the list of names.
static void suggest(Parser *p, Span at, const char *const *names, size_t count)
{
    const char *best = closest_name(span_text(at), at.len, names, count);

    if (best) {
        diag_help(p->d, "did you mean `%s`?", best);
        return;
    }
    StrBuf list = {0};
    for (size_t i = 0; i < count; i++)
        str_add(&list, "%s%s", i ? ", " : "", names[i]);
    diag_help(p->d, "use one of: %s", list.text);
    str_free(&list);
}

static void warn_host_input(Parser *p, int input, Span at)
{
    if (input > 2)
        return;
    diag_warning(p->d, "W0202", at, "`%s` is an input of the host's SPI link", SC_INPUTS[input]);
    diag_label(p->d, "this reads the host's signal");
    diag_help(p->d, "protocol inputs are ui3 to ui7 and uio0 to uio7");
}

// Remember the first place that needs a directive.
static void use(Parser *p, int what, Span at)
{
    if (!p->used_at[what].line)
        p->used_at[what] = at;
}

// ---- Directives: `.name object key=value ...`

typedef enum {
    NUMBER, CHOICE, INPUT_PIN, OUTPUT_PIN, QUALIFIER, NAME,
    LABEL,          // resolved at the end
    SOURCES,        // a list of choices, stored as one bit each
    PAD_RANGE,      // uio0:8
    BIT,            // a bit of IN can be written as its pin
} ParamKind;

typedef struct {
    const char        *key;
    ParamKind          kind;
    const char        *field;       // name in §4.11, after the object's prefix; NULL if not a field
    int                word, shift; // where it goes, relative to the object's first word
    int                min, max;    // NUMBER; stored as value - min
    const char *const *choices;     // CHOICE; stored as the position + min
    int                choice_count;
    uint16_t           enable;      // extra bits to set when the key is present
    const char        *enable_field;    // their name in §4.11, if they have their own
} Param;

typedef struct {
    bool set;
    int  value;
    int  count;                 // PAD_RANGE
    Span at;
} Value;

#define CHOICES(...) \
    .kind = CHOICE, .choices = (const char *const[]){ __VA_ARGS__ }, \
    .choice_count = COUNT(((const char *const[]){ __VA_ARGS__ }))
#define SHIFT_EVENTS CHOICES("T1P", "T1C", "T2P", "T2C", "E0", "E1", "E2", "E3")

enum { OUT_PIN, OUT_MODE, OUT_IDLE, OUT_INV, OUT_INIT, OUT_AUX, OUT_LANE, OUT_OE, OUT_NAME,
       OUT_PARAMS };
static const Param OUT[OUT_PARAMS] = {
    [OUT_PIN]  = { "pin",  .kind = OUTPUT_PIN },
    [OUT_MODE] = { "mode", CHOICES("pp", "od") },
    [OUT_IDLE] = { "idle", .field = ".IDLE", .shift = 0, .max = 1 },
    [OUT_INV]  = { "inv",  .field = ".INV", .shift = 1, .max = 1 },
    [OUT_INIT] = { "init", .field = ".INIT", .shift = 5, CHOICES("IDLE", "SA", "AUX", "Z") },
    [OUT_AUX]  = { "aux",  .field = ".AUX", .shift = 2,
                   CHOICES("CLK1", "CLK2", "MANCH", "NPART", "SBBIT", "E0LVL", "E1LVL", "ZERO") },
    [OUT_LANE] = { "lane", .field = ".LANE", .shift = 7, .max = 7 },
    [OUT_OE]   = { "oe",   .field = ".OE_LANE", .enable = 1 << 10, CHOICES("lane") },
    [OUT_NAME] = { "name", .kind = NAME },
};
enum { INIT_Z = 3, AUX_NPART = 3 };

enum { EVU_PIN, EVU_EDGE, EVU_STICKY, EVU_QUAL, EVU_NAME, EVU_PARAMS };
static const Param EVU[EVU_PARAMS] = {
    [EVU_PIN]    = { "pin",    .field = ".PIN", .shift = 0, .kind = INPUT_PIN },
    [EVU_EDGE]   = { "edge",   .field = ".MODE", .shift = 4, CHOICES("level", "rise", "fall", "both") },
    [EVU_STICKY] = { "sticky", .field = ".STICKY", .shift = 6, .max = 1 },
    [EVU_QUAL]   = { "qual",   .field = ".QPIN", .shift = 8, .kind = QUALIFIER, .enable = 1 << 7,
                     .enable_field = ".QEN" },
    [EVU_NAME]   = { "name",   .kind = NAME },
};

// Word offsets 0 PER, 1 CMP, 2 CTL, 3 FRAC (T1 only)
enum { TMR_PER, TMR_CMP, TMR_RLD, TMR_PSC, TMR_RST, TMR_ONESHOT, TMR_GATE, TMR_FRAC, TMR_PARAMS };
static const Param TMR[TMR_PARAMS] = {
    [TMR_PER]     = { "per",     .field = "_PER", .word = 0, .max = 0xFFFF },
    [TMR_CMP]     = { "cmp",     .field = "_CMP", .word = 1, .max = 0xFFFF },
    [TMR_RLD]     = { "rld",     .field = "_CTL.RLD", .word = 2, .shift = 0, .max = 15 },
    [TMR_PSC]     = { "psc",     .field = "_CTL.PSC", .word = 2, .shift = 4, .max = 3 },
    [TMR_RST]     = { "rst",     .field = "_CTL.RST_SEL", .word = 2, .shift = 7, .enable = 1 << 6,
                      .enable_field = "_CTL.RST_EN",
                      CHOICES("E0", "E1", "E2", "E3", "OTHERP", "OTHERC") },
    [TMR_ONESHOT] = { "oneshot", .field = "_CTL.ONESHOT", .word = 2, .shift = 10, .max = 1 },
    [TMR_GATE]    = { "gate",    .field = "_CTL.GATE", .word = 2, .shift = 11, .max = 1 },
    [TMR_FRAC]    = { "frac",    .field = "_FRAC", .word = 3, .max = 255 },
};

// The first five are the same for SA and SB
enum { SHF_ORDER, SHF_N, SHF_LANES, SHF_EV, SHF_STREAM, SHF_COMMON, SHF_PARAMS = SHF_COMMON + 2 };
enum { SB_PIN = SHF_COMMON };
#define SHIFTER_PARAMS \
    [SHF_ORDER]  = { "order",  .field = ".MSB", .shift = 4, CHOICES("lsb", "msb") }, \
    [SHF_N]      = { "n",      .field = ".N", .shift = 0, .min = 1, .max = 16 }, \
    [SHF_LANES]  = { "lanes",  .field = ".LANES", .shift = 5, CHOICES("1", "2", "4", "8") }, \
    [SHF_EV]     = { "ev",     .field = ".EV", .shift = 7, SHIFT_EVENTS }, \
    [SHF_STREAM] = { "stream", .field = ".STREAM", .shift = 10, .max = 1 }
static const Param SA[] = {
    SHIFTER_PARAMS,
    { "skip1", .field = ".SKIP1", .shift = 11, .max = 1 },
    { "udf",   .field = ".UDF", .shift = 12, CHOICES("0", "1", "hold") },
};
static const Param SB[] = {
    SHIFTER_PARAMS,
    [SB_PIN] = { "pin", .field = ".PIN", .shift = 11, .kind = INPUT_PIN },
};

// The object's first word is CNT_PRE
enum { CNT_PRE, CNT_DEC, CNT_INC, CNT_WRAP, CNT_PARAMS };
#define COUNTER_EVENTS CHOICES("E0", "E1", "E2", "E3", "T1P", "T2P", "SA.SHIFT", "SB.CAP")
static const Param CNT[CNT_PARAMS] = {
    [CNT_PRE]  = { "pre",  .field = "PRE", .word = 0, .max = 0xFFFF },
    [CNT_DEC]  = { "dec",  .field = "CTL.DEC_SEL", .word = 1, .shift = 1, .enable = 1 << 0,
                   .enable_field = "CTL.DEC_EN", COUNTER_EVENTS },
    [CNT_INC]  = { "inc",  .field = "CTL.INC_SEL", .word = 1, .shift = 5, .enable = 1 << 4,
                   .enable_field = "CTL.INC_EN", COUNTER_EVENTS },
    [CNT_WRAP] = { "wrap", .field = "CTL.WRAP", .word = 1, .shift = 8, .max = 1 },
};

enum { MATCH_VAL, MATCH_MASK, MATCH_PARAMS };
static const Param MATCH[MATCH_PARAMS] = {
    [MATCH_VAL]  = { "val",  .field = "VAL", .word = 0, .max = 0xFFFF },
    [MATCH_MASK] = { "mask", .field = "MASK", .word = 1, .max = 0xFFFF },
};

enum { PRE_EV, PRE_VEC, PRE_ALWAYS, PRE_PARAMS };
static const Param PRE[PRE_PARAMS] = {
    [PRE_EV]     = { "ev",     .field = ".EV", .shift = 1, .enable = 1 << 0, .enable_field = ".EN",
                     CHOICES("E0", "E1", "E2", "E3", "T1P", "T2P", "ERR", "EXT") },
    [PRE_VEC]    = { "vec",    .kind = LABEL },
    [PRE_ALWAYS] = { "always", .field = ".ALWAYS", .shift = 9, .max = 1 },
};
enum { PRE_EV_EXT = 7, PRE_VECTOR_SHIFT = 4 };

static const char *const EXT_SOURCES[] = {
    "E0", "E1", "E2", "E3", "T1P", "T2P", "MB", "SIG", "RXFULL", "ERR",
};
enum { EXT_MASK, EXT_MB, EXT_SIG, EXT_STICKY, EXT_PARAMS };
static const Param EXT[EXT_PARAMS] = {
    [EXT_MASK]   = { "mask",   .field = ".MASK", .shift = 0, .kind = SOURCES,
                     .choices = EXT_SOURCES, .choice_count = COUNT(EXT_SOURCES) },
    [EXT_MB]     = { "mb",     .field = ".MB_SEL", .shift = 10, .max = 3 },
    [EXT_SIG]    = { "sig",    .field = ".SIG_SEL", .shift = 12, .max = 7 },
    [EXT_STICKY] = { "sticky", .field = ".STICKY", .shift = 15, .max = 1 },
};

enum { DISP_SRC, DISP_BASE, DISP_WIDTH, DISP_PARAMS };
enum { DISP_SRC_IN = 3 };
static const Param DISP[DISP_PARAMS] = {
    [DISP_SRC]   = { "src",   .field = ".SRC", .shift = 0, CHOICES("SB", "FBNEW", "FAHEAD", "IN") },
    [DISP_BASE]  = { "base",  .field = ".BASE", .shift = 2, .kind = BIT, .max = 15 },
    [DISP_WIDTH] = { "width", .min = 2, .max = 3 },     // stored as WIDTH3 by parse_disp
};

enum { TAP_PINS, TAP_PARAMS };
static const Param TAP[TAP_PARAMS] = { [TAP_PINS] = { "pins", .kind = PAD_RANGE } };

static bool read_number(Parser *p, Span at, int min, int max, const char *what, int *value)
{
    char text[24];
    size_t len = at.len < sizeof text - 1 ? at.len : sizeof text - 1;
    memcpy(text, span_text(at), len);
    text[len] = '\0';

    bool hex = text[0] == '0' && (text[1] == 'x' || text[1] == 'X');
    char *end;
    errno = 0;
    unsigned long n = strtoul(hex ? text + 2 : text, &end, hex ? 16 : 10);
    if (text[0] < '0' || text[0] > '9' || *end || (hex && !text[2])) {
        diag_error(p->d, "E0109", at, "`%.*s` is not a number", SPAN(at));
        diag_help(p->d, "write a decimal number such as 433, or a hexadecimal one such as 0x1B1");
        return false;
    }
    if (errno || len < at.len || n < (unsigned long)min || n > (unsigned long)max) {
        diag_error(p->d, "E0110", at, "`%s` is out of range", what);
        diag_label(p->d, "must be %d to %d", min, max);
        return false;
    }
    *value = (int)n;
    return true;
}

static bool read_input(Parser *p, Span at, int *input)
{
    *input = find_name(at, SC_INPUTS, 16);
    if (*input < 0) {
        diag_error(p->d, "E0109", at, "`%.*s` is not an input pin", SPAN(at));
        diag_help(p->d, "protocol inputs are ui3 to ui7 and uio0 to uio7");
        return false;
    }
    warn_host_input(p, *input, at);
    return true;
}

static bool read_output(Parser *p, Span at, int *pad)
{
    *pad = find_name(at, SC_PADS, PAD_COUNT);
    if (*pad >= 0)
        return true;
    if (span_is(at, "uo0")) {
        diag_error(p->d, "E0202", at, "`uo0` cannot be used as an output");
        diag_label(p->d, "the chip sends data to the host on this pin");
    } else if (find_name(at, SC_INPUTS, 8) >= 0) {
        diag_error(p->d, "E0202", at, "`%.*s` cannot be used as an output", SPAN(at));
        diag_label(p->d, "this pin is an input only");
    } else {
        diag_error(p->d, "E0109", at, "`%.*s` is not an output pin", SPAN(at));
    }
    diag_help(p->d, "output pins are uo1 to uo7 and uio0 to uio7");
    return false;
}

static void set_field(Parser *p, const char *object, const char *field, int word, uint16_t bits,
                      const char *value, Span at)
{
    ScProgram *prog = p->prog;

    prog->cfg[word] |= bits;
    prog->cfg_at[word] = at;
    prog->fields = xrealloc(prog->fields, (prog->field_count + 1) * sizeof *prog->fields);
    ScField *f = &prog->fields[prog->field_count++];
    f->word = word;
    snprintf(f->name, sizeof f->name, "%s%s", object, field);
    snprintf(f->value, sizeof f->value, "%s", value);
}

// Read `key=value ...` to the end of the line. `object` is the prefix of the
// field names and `base` its first configuration word; messages call it p->object. After an error in one
// parameter the rest are still read, as far as that makes sense.
static bool read_params(Parser *p, const char *object, int base, const Param *params, int count,
                        Value *values)
{
    const char *keys[OUT_PARAMS];       // OUT has the most parameters
    bool ok = true;

    for (int i = 0; i < count; i++) {
        keys[i] = params[i].key;
        values[i] = (Value){0};
    }
    while (p->lx.tok.kind != TOK_END) {
        Span key, at;
        if (!expect_word(p, "a parameter such as `name=value`", &key) ||
            !expect_punct(p, '=', "`=` after the parameter name"))
            return false;
        if (is_punct(p, '^')) {         // the only value that is not a word
            at = p->lx.tok.at;
            lex_next(&p->lx);
        } else if (!expect_word(p, "a value after `=`", &at)) {
            return false;
        }

        int i = find_name(key, keys, (size_t)count);
        if (i < 0) {
            diag_error(p->d, "E0107", key, "`%s` has no parameter `%.*s`", p->object, SPAN(key));
            suggest(p, key, keys, (size_t)count);
            ok = false;
            while (accept_punct(p, ':') || accept_punct(p, ','))
                if (!expect_word(p, "a value", &at))
                    return false;
            continue;
        }
        if (values[i].set) {
            diag_error(p->d, "E0108", key, "`%.*s` is given twice", SPAN(key));
            diag_help(p->d, "remove one of them");
            ok = false;
            continue;
        }

        const Param *param = &params[i];
        int value = 0, bits = 0, level = 0, pads = 0;
        char text[sizeof ((ScField *)0)->value] = "";
        Span level_at, item;
        switch (param->kind) {
        case BIT:
        case NUMBER:
            if (param->kind == BIT)
                value = find_name(at, SC_INPUTS, 16);
            if ((param->kind == NUMBER || value < 0) &&
                !read_number(p, at, param->min, param->max, param->key, &value)) {
                ok = false;
                continue;
            }
            bits = value - param->min;
            snprintf(text, sizeof text, "%d", value);
            break;
        case CHOICE:
            value = find_name(at, param->choices, (size_t)param->choice_count);
            bits = value + param->min;
            if (value < 0) {
                diag_error(p->d, "E0109", at, "`%.*s` is not a value for `%s`", SPAN(at), param->key);
                suggest(p, at, param->choices, (size_t)param->choice_count);
                ok = false;
                continue;
            }
            snprintf(text, sizeof text, "%s", param->choices[value]);
            break;
        case OUTPUT_PIN:
            if (!read_output(p, at, &value)) {
                ok = false;
                continue;
            }
            break;
        case QUALIFIER:
            if (!expect_punct(p, ':', "`:` and a level, as in `qual=uio0:1`") ||
                !expect_word(p, "a level, 0 or 1", &level_at))
                return false;
            if (!read_number(p, level_at, 0, 1, "level", &level)) {
                ok = false;
                continue;
            }
            // fall through
        case INPUT_PIN:
            if (!read_input(p, at, &value)) {
                ok = false;
                continue;
            }
            bits = value | level << 4;      // QLVL is the bit above QPIN
            snprintf(text, sizeof text, "%s%s", SC_INPUTS[value],
                     param->kind == INPUT_PIN ? "" : level ? ":1" : ":0");
            break;
        case NAME:
        case LABEL: {
            const char *what = param->kind == NAME ? "name" : "label";
            if (!is_label(at)) {
                diag_error(p->d, "E0109", at, "`%.*s` is not a valid %s", SPAN(at), what);
                diag_help(p->d, "a %s starts with a letter or `_` and has only letters, digits and `_`", what);
                ok = false;
                continue;
            }
            break;
        }
        case SOURCES: {
            bool known = true;
            for (item = at;;) {
                int source = find_name(item, param->choices, (size_t)param->choice_count);
                if (source < 0) {
                    diag_error(p->d, "E0109", item, "`%.*s` is not a value for `%s`", SPAN(item), param->key);
                    suggest(p, item, param->choices, (size_t)param->choice_count);
                    known = false;
                } else {
                    value |= 1 << source;
                }
                if (!accept_punct(p, ','))
                    break;
                if (!expect_word(p, "a source after `,`", &item))
                    return false;
            }
            if (!known) {
                ok = false;
                continue;
            }
            bits = value;
            for (int k = 0; k < param->choice_count; k++)
                if (value & 1 << k)
                    snprintf(text + strlen(text), sizeof text - strlen(text), "%s%s", *text ? "," : "",
                             param->choices[k]);
            break;
        }
        case PAD_RANGE:
            if (!expect_punct(p, ':', "`:` and the number of pins, as in `pins=uio0:8`") ||
                !expect_word(p, "the number of pins, 1 to 8", &level_at))
                return false;
            if (!read_output(p, at, &value) ||
                !read_number(p, level_at, 1, SC_TAPS, "number of pins", &pads)) {
                ok = false;
                continue;
            }
            break;
        }
        values[i] = (Value){ true, value, pads, at };
        if (param->enable_field)
            set_field(p, object, param->enable_field, base + param->word, param->enable, "1", at);
        if (param->field)
            set_field(p, object, param->field, base + param->word,
                      (uint16_t)(bits << param->shift | param->enable), text, at);
    }
    return ok;
}

// Read the object of a directive, e.g. `T1`, and reject a second line for it.
static int read_object(Parser *p, const char *directive, const char *const *names, size_t count,
                       Span *earlier)
{
    Span at;
    char expected[40];

    snprintf(expected, sizeof expected, "a name after `%s`, such as `%s`", directive, names[0]);
    if (!expect_word(p, expected, &at))
        return -1;
    int i = find_name(at, names, count);
    if (i < 0) {
        diag_error(p->d, "E0109", at, "`%s` has no `%.*s`", directive, SPAN(at));
        suggest(p, at, names, count);
        return -1;
    }
    if (earlier[i].line) {
        diag_error(p->d, "E0113", at, "`%s %s` is given twice", directive, names[i]);
        diag_note(p->d, "the first one is on %s", span_place(earlier[i], at));
        diag_help(p->d, "put all its parameters on one line");
        return -1;
    }
    earlier[i] = at;
    p->object = names[i];
    return i;
}

static void missing_param(Parser *p, Span at, const char *key, const char *why)
{
    diag_error(p->d, "E0111", at, "`%.*s` needs `%s=`", SPAN(at), key);
    diag_help(p->d, "%s", why);
}

// Record the name of a pin. Two directives may share a name only if they use
// the same pin, e.g. an output and an event unit on an I2C data line.
static void add_name(Parser *p, Span at, const char *pin)
{
    for (int i = 0; i < p->name_count; i++) {
        Span other = p->names[i].at;
        if (other.len != at.len || memcmp(span_text(other), span_text(at), at.len) != 0 ||
            strcmp(p->names[i].pin, pin) == 0)
            continue;
        diag_error(p->d, "E0203", at, "the name `%.*s` is used for two pins", SPAN(at));
        diag_label(p->d, "names `%s` here", pin);
        diag_note(p->d, "it already names `%s` (%s)", p->names[i].pin, span_place(other, at));
        diag_help(p->d, "give each pin its own name");
        return;
    }
    p->names[p->name_count].at = at;
    p->names[p->name_count++].pin = pin;
}

// What already drives a pad, for messages, or NULL. Sets its place.
static const char *pad_owner(const ScProgram *prog, int pad, Span *at)
{
    static const char *const NAMES[] = { "O0", "O1", "O2", "O3", "O4", "O5" };

    for (int i = 0; i < SC_OUTPUTS; i++)
        if (prog->outputs[i].pad == pad) {
            *at = prog->outputs[i].pad_at;
            return NAMES[i];
        }
    if (pad >= prog->tap_pad && pad < prog->tap_pad + prog->tap_count) {
        *at = prog->tap_at;
        return ".tap";
    }
    return NULL;
}

// Report a pad that something else drives already.
static bool pad_is_free(Parser *p, int pad, Span at, const char *driver)
{
    Span earlier;
    const char *owner = pad_owner(p->prog, pad, &earlier);

    if (!owner)
        return true;
    diag_error(p->d, "E0201", at, "pin `%s` is driven by two outputs", SC_PADS[pad]);
    diag_label(p->d, "`%s` drives `%s` here", driver, SC_PADS[pad]);
    diag_note(p->d, "`%s` already drives `%s` (%s)", owner, SC_PADS[pad], span_place(earlier, at));
    diag_help(p->d, "give each output its own pin: uo1 to uo7 or uio0 to uio7");
    return false;
}

static void parse_out(Parser *p)
{
    static const char *const NAMES[] = { "O0", "O1", "O2", "O3", "O4", "O5" };
    static const char *const PREFIX[] = { "OUT0", "OUT1", "OUT2", "OUT3", "OUT4", "OUT5" };
    ScProgram *prog = p->prog;
    Value v[OUT_PARAMS];
    Span earlier[SC_OUTPUTS];

    for (int i = 0; i < SC_OUTPUTS; i++)
        earlier[i] = prog->outputs[i].at;
    int k = read_object(p, ".out", NAMES, COUNT(NAMES), earlier);
    if (k < 0)
        return;
    ScOutput *out = &prog->outputs[k];
    out->at = earlier[k];
    if (!read_params(p, PREFIX[k], CFG_OUT + k, OUT, OUT_PARAMS, v))
        return;

    out->mode = (uint8_t)v[OUT_MODE].value;
    out->idle = (uint8_t)v[OUT_IDLE].value;
    out->init = (uint8_t)v[OUT_INIT].value;
    p->lane_set[k] = v[OUT_LANE].set;
    out->name = v[OUT_NAME].at;
    if (!v[OUT_PIN].set) {              // an output without a pin is allowed (§7.10)
        if (v[OUT_NAME].set)
            missing_param(p, out->at, "pin", "`name` is the name of the pin: add `pin=`, or remove `name=`");
        return;
    }

    int pad = v[OUT_PIN].value;
    if (!pad_is_free(p, pad, v[OUT_PIN].at, NAMES[k]))
        return;
    out->pad = pad;
    out->pad_at = v[OUT_PIN].at;
    if (v[OUT_NAME].set)
        add_name(p, v[OUT_NAME].at, SC_PADS[pad]);

    bool is_uo = SC_PADS[pad][2] != 'o';
    if (is_uo && (out->mode || out->init == INIT_Z)) {
        Value *cause = out->mode ? &v[OUT_MODE] : &v[OUT_INIT];
        diag_warning(p->d, "W0201", cause->at, "`%s` cannot stop driving", SC_PADS[pad]);
        diag_label(p->d, "has no effect on a `uo` pin");
        diag_help(p->d, "use one of uio0 to uio7 for an output that must be released");
    }
}

static void parse_evu(Parser *p)
{
    static const char *const NAMES[] = { "E0", "E1", "E2", "E3" };
    static const char *const PREFIX[] = { "EVU0", "EVU1", "EVU2", "EVU3" };
    Value v[EVU_PARAMS];
    int k = read_object(p, ".evu", NAMES, COUNT(NAMES), p->evu_at);

    if (k < 0 || !read_params(p, PREFIX[k], CFG_EVU + k, EVU, EVU_PARAMS, v))
        return;
    if (!v[EVU_PIN].set) {
        missing_param(p, p->evu_at[k], "pin", "name the input pin to watch, e.g. `pin=ui3`");
        return;
    }
    p->prog->event_names[k] = v[EVU_NAME].at;
    if (v[EVU_NAME].set)
        add_name(p, v[EVU_NAME].at, SC_INPUTS[v[EVU_PIN].value]);
}

static void parse_tmr(Parser *p)
{
    static const char *const NAMES[] = { "T1", "T2" };
    Value v[TMR_PARAMS] = {0};
    int k = read_object(p, ".tmr", NAMES, COUNT(NAMES), p->tmr_at);

    // `frac` is last in the table and exists on T1 only
    if (k < 0 || !read_params(p, NAMES[k], k ? CFG_T2 : CFG_T1, TMR, k ? TMR_FRAC : TMR_PARAMS, v))
        return;
    if (!v[TMR_PER].set) {
        missing_param(p, p->tmr_at[k], "per", "a period lasts `per` + 1 clocks");
        return;
    }
    if (v[TMR_RLD].value > v[TMR_PER].value) {
        diag_error(p->d, "E0404", v[TMR_RLD].at, "`rld` is larger than `per`");
        diag_label(p->d, "must be at most %d", v[TMR_PER].value);
        diag_note(p->d, "the timer starts at `rld` and counts up to `per`, so it would miss its end");
    }
}

static void parse_shf(Parser *p)
{
    static const char *const NAMES[] = { "SA", "SB" };
    static const char *const PREFIX[] = { "SA_CFG", "SB_CFG" };
    Value v[SHF_PARAMS];
    int k = read_object(p, ".shf", NAMES, COUNT(NAMES), p->shf_at);

    if (k < 0 || !read_params(p, PREFIX[k], k ? CFG_SB : CFG_SA, k ? SB : SA,
                              k ? COUNT(SB) : COUNT(SA), v))
        return;
    if (!v[SHF_N].set) {
        missing_param(p, p->shf_at[k], "n", "`n` is the number of bits in a word, 1 to 16");
        return;
    }

    int n = v[SHF_N].value, lanes = 1 << v[SHF_LANES].value;
    if (k == 0)
        p->sa_lanes = lanes;
    if (n % lanes) {
        diag_error(p->d, "E0405", v[SHF_N].at, "`n` must be a multiple of `lanes`");
        diag_label(p->d, "%d is not a multiple of %d", n, lanes);
        diag_note(p->d, "the shifter moves %d bits at a time", lanes);
    }
    if (k == 0)
        return;
    if (!v[SB_PIN].set) {
        missing_param(p, p->shf_at[k], "pin", "name the input pin to sample, e.g. `pin=ui3`");
    } else if (v[SB_PIN].value + lanes > 16) {
        diag_error(p->d, "E0406", v[SB_PIN].at, "not enough input pins for %d lanes", lanes);
        diag_label(p->d, "only %d input%s from here on", 16 - v[SB_PIN].value,
                   v[SB_PIN].value == 15 ? "" : "s");
        diag_help(p->d, "with %d lanes the first pin can be at most `%s`", lanes, SC_INPUTS[16 - lanes]);
    }
}

static void parse_cnt(Parser *p)
{
    Value v[CNT_PARAMS];

    read_params(p, "CNT_", CFG_CNT, CNT, CNT_PARAMS, v);
}

static void parse_match(Parser *p)
{
    Value v[MATCH_PARAMS];

    p->set_up[USE_MATCH] = true;
    if (!read_params(p, "MATCH_", CFG_MATCH, MATCH, MATCH_PARAMS, v))
        return;
    if (!v[MATCH_VAL].set)
        missing_param(p, p->directive, "val", "`val` is the value SB is compared with, e.g. `val=0x7E`");
    if (!v[MATCH_MASK].set)
        missing_param(p, p->directive, "mask", "`mask` has a 1 for every bit to compare, e.g. `mask=0xFF`");
}

static void parse_pre(Parser *p)
{
    static const char *const NAMES[] = { "P0", "P1" };
    static const char *const PREFIX[] = { "PRE0", "PRE1" };
    Value v[PRE_PARAMS];
    int k = read_object(p, ".pre", NAMES, COUNT(NAMES), p->pre_at);

    if (k < 0 || !read_params(p, PREFIX[k], CFG_PRE + k, PRE, PRE_PARAMS, v))
        return;
    if (!v[PRE_EV].set)
        missing_param(p, p->pre_at[k], "ev", "name the event that causes the jump, e.g. `ev=E1`");
    else if (v[PRE_EV].value == PRE_EV_EXT)
        use(p, USE_EXT, v[PRE_EV].at);
    if (!v[PRE_VEC].set)
        missing_param(p, p->pre_at[k], "vec", "name the state to jump to, e.g. `vec=ABORT`");
    p->vec_label[k] = v[PRE_VEC].at;
}

static void parse_ext(Parser *p)
{
    Value v[EXT_PARAMS];

    p->set_up[USE_EXT] = true;
    if (read_params(p, "EXT_CFG", CFG_EXT, EXT, EXT_PARAMS, v) && !v[EXT_MASK].set)
        missing_param(p, p->directive, "mask", "list the sources to watch, e.g. `mask=E0,T2P`");
}

static void parse_disp(Parser *p)
{
    Value v[DISP_PARAMS];

    p->set_up[USE_DISP] = true;
    if (!read_params(p, "DISP_CFG", CFG_DISP, DISP, DISP_PARAMS, v))
        return;
    if (!v[DISP_SRC].set)
        missing_param(p, p->directive, "src", "name where the bits come from: SB, FBNEW, FAHEAD or IN");
    if (!v[DISP_WIDTH].set) {
        missing_param(p, p->directive, "width", "`width` is the number of bits: 2 for 4 targets, 3 for 8");
        return;
    }
    if (v[DISP_BASE].set && v[DISP_SRC].set && v[DISP_SRC].value != DISP_SRC_IN &&
        find_name(v[DISP_BASE].at, SC_INPUTS, 16) >= 0) {
        diag_error(p->d, "E0109", v[DISP_BASE].at, "`base` can only be a pin with `src=IN`");
        diag_help(p->d, "write the number of the lowest bit, 0 to 14");
    }
    int width = v[DISP_WIDTH].value;
    p->disp_targets = 1 << width;
    set_field(p, "DISP_CFG", ".WIDTH3", CFG_DISP, (uint16_t)((width == 3) << 6), width == 3 ? "1" : "0",
              v[DISP_WIDTH].at);
    if (v[DISP_BASE].value + width > 16) {
        diag_error(p->d, "E0110", v[DISP_BASE].at, "`base` is out of range");
        diag_label(p->d, "must be 0 to %d with `width=%d`", 16 - width, width);
    }
}

static void parse_pat(Parser *p)
{
    static const char *const NAMES[] = { "P1", "P2", "P3", "P4", "P5" };
    static const char *const OUTPUTS[] = { "O0", "O1", "O2", "O3", "O4", "O5" };
    Param params[SC_OUTPUTS];
    char fields[SC_OUTPUTS][32];
    Value v[SC_OUTPUTS];
    int k = read_object(p, ".pat", NAMES, COUNT(NAMES), p->pat_at);

    if (k < 0)
        return;
    p->set_up[USE_PAT + k] = true;
    // Each output has a word with its code in every pattern
    for (int i = 0; i < SC_OUTPUTS; i++) {
        snprintf(fields[i], sizeof fields[i], "%d.PAT%d", i, k + 1);
        params[i] = (Param){ OUTPUTS[i], .field = fields[i], .word = i, .shift = 3 * k, .kind = CHOICE,
                             .min = 1, .choices = SC_PIN_CODES + 1, .choice_count = 7 };
    }
    if (p->lx.tok.kind == TOK_END) {
        unexpected(p, "the outputs to set, such as `O0=1`");
        return;
    }
    read_params(p, "PATO", CFG_PAT, params, SC_OUTPUTS, v);
}

static void parse_tap(Parser *p)
{
    ScProgram *prog = p->prog;
    Value v[TAP_PARAMS];

    if (prog->sc % 2) {
        diag_error(p->d, "E0204", p->directive, "`.tap` cannot be used on `sc%d`", prog->sc);
        diag_help(p->d, "only sc0 and sc2 can send SA lanes straight to pins");
        return;
    }
    if (!read_params(p, "TAP", 0, TAP, TAP_PARAMS, v))
        return;
    if (!v[TAP_PINS].set) {
        missing_param(p, p->directive, "pins", "give the first pin and how many, e.g. `pins=uio0:8`");
        return;
    }
    int pad = v[TAP_PINS].value, count = v[TAP_PINS].count;
    int left = (SC_PADS[pad][1] == 'o' ? PAD_UIO0 : PAD_COUNT) - pad;
    if (count > left) {
        diag_error(p->d, "E0205", v[TAP_PINS].at, "not enough pins for %d lanes", count);
        diag_label(p->d, "only %d pin%s from here on", left, left == 1 ? "" : "s");
        return;
    }
    for (int i = 0; i < count; i++)
        if (!pad_is_free(p, pad + i, v[TAP_PINS].at, ".tap"))
            return;
    prog->tap_pad = pad;
    prog->tap_count = count;
    prog->tap_at = v[TAP_PINS].at;
}

static void parse_sbit(Parser *p)
{
    static const char *const NAMES[] = { "SA", "SB" };
    Span at;

    if (!expect_word(p, "`SA` or `SB` after `.sbit`", &at))
        return;
    int k = find_name(at, NAMES, COUNT(NAMES));
    if (k < 0) {
        diag_error(p->d, "E0109", at, "`%.*s` is not a value for `.sbit`", SPAN(at));
        suggest(p, at, NAMES, COUNT(NAMES));
        return;
    }
    if (expect_end(p))
        set_field(p, "SEQ_CFG", ".SBIT_SRC", CFG_SEQ, (uint16_t)(k << 13), NAMES[k], at);
}

// The value of `.split` or `.base`. -1 after an error.
static int read_rows(Parser *p, const char *const *values, size_t count, const char *help)
{
    Span at;
    char expected[40];

    snprintf(expected, sizeof expected, "a number after `%s`", p->object);
    if (!expect_word(p, expected, &at))
        return -1;
    int i = find_name(at, values, count);
    if (i < 0) {
        diag_error(p->d, "E0109", at, "`%.*s` is not a value for `%s`", SPAN(at), p->object);
        diag_help(p->d, "%s", help);
        return -1;
    }
    return expect_end(p) ? i : -1;
}

static void parse_split(Parser *p)
{
    static const char *const VALUES[] = { "24", "32" };
    ScProgram *prog = p->prog;

    if (prog->sc % 2) {
        diag_error(p->d, "E0303", p->directive, "`.split` cannot be used on `sc%d`", prog->sc);
        diag_help(p->d, "only sc0 can borrow states from sc1, and sc2 from sc3");
        return;
    }
    int i = read_rows(p, VALUES, COUNT(VALUES), "use 24 to borrow 8 states from the partner, or 32 to borrow all 16");
    prog->split = i == 0 ? 24 : SC_MAX_ROWS;        // after an error: the most, not to report the states too
    prog->split_at = p->directive;
    if (i >= 0)
        set_field(p, "SEQ_CFG", ".SPLIT", CFG_SEQ, (uint16_t)((i + 1) << 5), VALUES[i], p->directive);
}

static void parse_base(Parser *p)
{
    static const char *const VALUES[] = { "8" };
    ScProgram *prog = p->prog;

    if (prog->sc % 2 == 0) {
        diag_error(p->d, "E0303", p->directive, "`.base` cannot be used on `sc%d`", prog->sc);
        diag_help(p->d, "only sc1 and sc3 can lend their first 8 states; sc%d always starts at state 0", prog->sc);
        return;
    }
    if (read_rows(p, VALUES, 1, "the only value is 8: the partner borrows states 0 to 7") < 0)
        return;
    prog->base = SC_BASE;
    prog->base_at = p->directive;
}

static void parse_entry(Parser *p)
{
    ScProgram *prog = p->prog;
    Span at;

    if (!expect_label(p, "a label after `.entry`", &at) || !expect_end(p))
        return;
    if (prog->entry_label.line) {
        diag_error(p->d, "E0113", at, "`.entry` is given twice");
        diag_note(p->d, "the first one is on %s", span_place(prog->entry_label, at));
        return;
    }
    prog->entry_label = at;
}

static void parse_directive(Parser *p)
{
    static const char *const NAMES[] = {
        ".out", ".evu", ".tmr", ".shf", ".pre", ".pat", ".entry",
        ".cnt", ".match", ".ext", ".disp", ".tap", ".sbit", ".split", ".base",
        // dealt with by the reader; here for "did you mean"
        ".core", ".include",
    };
    static void (*const PARSE[])(Parser *) = {
        parse_out, parse_evu, parse_tmr, parse_shf, parse_pre, parse_pat, parse_entry,
        parse_cnt, parse_match, parse_ext, parse_disp, parse_tap, parse_sbit, parse_split, parse_base,
    };
    enum { FIRST_ONCE = 7 };            // from here on a directive has no object: one line each
    _Static_assert(COUNT(PARSE) <= MAX_DIRECTIVES, "once_at is too small");
    Span at = p->lx.tok.at;
    int i = find_name(at, NAMES, COUNT(NAMES));

    lex_next(&p->lx);
    if (i < 0) {
        diag_error(p->d, "E0102", at, "unknown directive `%.*s`", SPAN(at));
        suggest(p, at, NAMES, COUNT(NAMES));
        return;
    }
    if (i >= FIRST_ONCE) {
        if (p->once_at[i].line) {
            diag_error(p->d, "E0113", at, "`%s` is given twice", NAMES[i]);
            diag_note(p->d, "the first one is on %s", span_place(p->once_at[i], at));
            diag_help(p->d, "put everything on one line");
            return;
        }
        p->once_at[i] = at;
    }
    p->directive = at;
    p->object = NAMES[i];
    PARSE[i](p);
}

// ---- States: `LABEL : COND ? T : F | actions` or `LABEL : -> T | actions`

typedef struct {
    Span pin;                   // line 0 if there is none yet
    int  op_count;
} Actions;

static bool add_pin_action(Parser *p, ScState *s, Actions *a, Span at, int osel, int pop)
{
    if (a->pin.line) {
        diag_error(p->d, "E0401", at, "a state can only have one pin action");
        diag_label(p->d, "second pin action");
        diag_note(p->d, "the first one is `%.*s`", SPAN(a->pin));
        diag_help(p->d, "move one of them to another state");
        return false;
    }
    a->pin = at;
    s->osel = (uint8_t)osel;
    s->pop = (uint8_t)pop;
    return true;
}

static bool add_micro_op(Parser *p, ScState *s, Actions *a, Span at, int op)
{
    if (a->op_count == 2) {
        diag_error(p->d, "E0402", at, "a state can only have two micro-ops");
        diag_label(p->d, "third micro-op");
        diag_help(p->d, "move one of them to another state");
        return false;
    }

    bool takes_word = op == OP_SA_LOAD || op == OP_CNT_LDF || op == OP_SA_SKIP;
    int first = a->op_count ? s->ops[0] : OP_NOP;
    if (takes_word && (first == OP_SA_LOAD || first == OP_CNT_LDF || first == OP_SA_SKIP)) {
        diag_error(p->d, "E0403", at, "`%s` and `%s` cannot be in the same state",
                   SC_MICRO_OPS[first], SC_MICRO_OPS[op]);
        diag_label(p->d, "also takes a word from FIFO A");
        diag_note(p->d, "only one word can be taken from FIFO A per clock");
        diag_help(p->d, "move one of them to another state");
        return false;
    }
    s->ops[a->op_count++] = (uint8_t)op;
    if (op == OP_DISP) {
        s->disp_at = at;
        use(p, USE_DISP, at);
    }
    return true;
}

static Span join(Span from, Span to)
{
    from.len = to.col + to.len - from.col;
    return from;
}

static bool parse_action(Parser *p, ScState *s, Actions *a)
{
    Span at, value;

    if (accept_punct(p, '[')) {
        if (!expect_word(p, "`PE]`", &at))
            return false;
        if (!span_is(at, "PE")) {
            diag_error(p->d, "E0103", at, "unknown action `[%.*s]`", SPAN(at));
            diag_help(p->d, "the only one in brackets is `[PE]`");
            return false;
        }
        if (!expect_punct(p, ']', "`]` after `[PE`"))
            return false;
        s->pe = true;
        return true;
    }
    if (!expect_word(p, "an action", &at))
        return false;

    const char *text = span_text(at);
    bool is_output = at.len == 2 && text[0] == 'O' && text[1] >= '0' && text[1] <= '9';
    bool is_lanes = span_is(at, "LANES"), is_all = span_is(at, "ALL");

    if (is_output && text[1] > '5') {
        diag_error(p->d, "E0103", at, "there is no output `%.*s`", SPAN(at));
        diag_help(p->d, "the outputs are O0 to O5");
        return false;
    }
    if (is_output && is_punct(p, '^')) {
        at = join(at, p->lx.tok.at);
        lex_next(&p->lx);
        return add_pin_action(p, s, a, at, text[1] - '0', PIN_TOGGLE);
    }
    if (is_output || is_lanes || is_all) {
        static const char *const ALL_CODES[] = { "Z", "IDLE" };
        static const char *const CODES[] = { "0", "1", "Z", "SA", "AUX", "IDLE" };
        const char *const *names = is_all ? ALL_CODES : CODES;
        size_t count = is_all ? COUNT(ALL_CODES) : COUNT(CODES);

        if (!expect_punct(p, '=', is_output ? "`=` or `^` after the output" : "`=`") ||
            !expect_word(p, "a value after `=`", &value))
            return false;
        if (find_name(value, names, count) < 0) {
            diag_error(p->d, "E0109", value, "`%.*s` is not a value for `%.*s`", SPAN(value), SPAN(at));
            suggest(p, value, names, count);
            return false;
        }
        int osel = is_all ? OSEL_GROUP : is_lanes ? OSEL_LANES : text[1] - '0';
        int pop = is_all ? (span_is(value, "Z") ? GROUP_RELEASE : GROUP_IDLE)
                         : find_name(value, SC_PIN_CODES, 8);
        return add_pin_action(p, s, a, join(at, value), osel, pop);
    }
    if (span_is(at, "PE")) {
        diag_error(p->d, "E0103", at, "unknown action `PE`");
        diag_help(p->d, "write it as `[PE]`");
        return false;
    }
    if (at.len == 4 && memcmp(text, "PAT", 3) == 0 && text[3] >= '1' && text[3] <= '5') {
        use(p, USE_PAT + text[3] - '1', at);
        return add_pin_action(p, s, a, at, OSEL_GROUP, text[3] - '0');
    }

    int op = find_name(at, SC_MICRO_OPS, 32);
    if (op >= 0)
        return add_micro_op(p, s, a, at, op);
    diag_error(p->d, "E0103", at, "unknown action `%.*s`", SPAN(at));
    const char *best = closest_name(text, at.len, SC_MICRO_OPS, 32);
    if (best)
        diag_help(p->d, "did you mean `%s`?", best);
    else
        diag_help(p->d, "an action is a pin action such as `O0=1`, or a micro-op such as `T1.GO`");
    return false;
}

static void parse_state(Parser *p)
{
    ScProgram *prog = p->prog;
    Actions actions = {0};
    Span label, cond;

    if (!expect_label(p, "a label or a directive", &label))
        return;
    for (size_t i = 0; i < prog->state_count; i++)
        if (prog->states[i].label.len == label.len &&
            memcmp(span_text(prog->states[i].label), span_text(label), label.len) == 0) {
            diag_error(p->d, "E0106", label, "label `%.*s` is used twice", SPAN(label));
            diag_note(p->d, "it is first used on %s", span_place(prog->states[i].label, label));
            diag_help(p->d, "every state needs its own label");
            break;
        }

    // The state counts even if the rest of the line is wrong, so that jumps to
    // it are not reported as well.
    prog->states = xrealloc(prog->states, (prog->state_count + 1) * sizeof *prog->states);
    ScState *s = &prog->states[prog->state_count++];
    *s = (ScState){ .label = label };

    if (!accept_punct(p, ':')) {
        unexpected(p, "`:` after the label");
        diag_help(p->d, "a state looks like `RUN : T1P ? NEXT : RUN | T1.GO`");
        return;
    }

    Span t, f;
    if (p->lx.tok.kind == TOK_ARROW) {
        lex_next(&p->lx);
        if (!expect_label(p, "the label to jump to", &t))
            return;
        f = t;
    } else {
        if (!expect_word(p, "a condition or `->`", &cond))
            return;
        int c = find_name(cond, SC_CONDITIONS, 32);
        if (c < 0) {
            diag_error(p->d, "E0104", cond, "unknown condition `%.*s`", SPAN(cond));
            suggest(p, cond, SC_CONDITIONS, 32);
            return;
        }
        s->cond = (uint8_t)c;
        if (c >= 16)
            warn_host_input(p, c - 16, cond);
        if (c == COND_MATCH || c == COND_EXT)
            use(p, c == COND_MATCH ? USE_MATCH : USE_EXT, cond);
        if (!expect_punct(p, '?', "`?` after the condition") ||
            !expect_label(p, "the label to go to if the condition is true", &t) ||
            !expect_punct(p, ':', "`:` and the label to go to if the condition is false") ||
            !expect_label(p, "the label to go to if the condition is false", &f))
            return;
    }
    s->t_label = t;
    s->f_label = f;

    if (accept_punct(p, '|')) {
        do {
            if (!parse_action(p, s, &actions))
                return;
        } while (accept_punct(p, ','));
        if (p->lx.tok.kind != TOK_END)
            unexpected(p, "`,` or the end of the line");
    } else if (p->lx.tok.kind != TOK_END) {
        unexpected(p, "`|` before the actions");
    }
}

// ---- Checks on the whole program

static bool resolve(Parser *p, Span label, uint8_t *number)
{
    const ScProgram *prog = p->prog;

    if (!label.line)
        return false;
    for (size_t i = 0; i < prog->state_count; i++) {
        Span at = prog->states[i].label;
        if (at.len == label.len && memcmp(span_text(at), span_text(label), at.len) == 0) {
            *number = (uint8_t)(prog->base + (int)i);
            return true;
        }
    }

    // Names for "did you mean" need NUL-terminated copies
    const char **names = xrealloc(NULL, (prog->state_count + 1) * sizeof *names);
    for (size_t i = 0; i < prog->state_count; i++)
        names[i] = strndup(span_text(prog->states[i].label), prog->states[i].label.len);
    const char *best = closest_name(span_text(label), label.len, names, prog->state_count);

    diag_error(p->d, "E0105", label, "there is no state called `%.*s`", SPAN(label));
    if (best)
        diag_help(p->d, "did you mean `%s`?", best);
    else
        diag_help(p->d, "add a line starting with `%.*s :`", SPAN(label));

    for (size_t i = 0; i < prog->state_count; i++)
        free((char *)names[i]);
    free(names);
    return false;
}

static void check_disp(Parser *p, const ScState *s)
{
    int n = p->disp_targets, over = n ? s->t % n : 0;

    if (s->t != s->f) {
        diag_error(p->d, "E0408", s->disp_at, "a state with `DISP` cannot have a condition");
        diag_help(p->d, "write it as `%.*s : -> %.*s | DISP`", SPAN(s->label), SPAN(s->t_label));
        return;
    }
    if (!over)
        return;
    diag_error(p->d, "E0409", s->t_label, "the first target of `DISP` must have a number divisible by %d", n);
    diag_label(p->d, "this is state %d", s->t);
    diag_note(p->d, "`DISP` puts its bits in the low bits of the state number");
    if (s->t - over + n < p->prog->base + sc_capacity(p->prog))
        diag_help(p->d, "reorder the states so that `%.*s` is state %d or %d", SPAN(s->t_label),
                  s->t - over, s->t - over + n);
    else
        diag_help(p->d, "reorder the states so that `%.*s` is state %d", SPAN(s->t_label), s->t - over);
}

// Using something no directive sets up would do nothing, or always the same.
static void check_uses(Parser *p)
{
    static const char *const DIRECTIVES[USES] = {
        ".match val=0x7E mask=0xFF", ".ext mask=E0", ".disp src=SB base=0 width=2",
        ".pat P1 O0=1", ".pat P2 O0=1", ".pat P3 O0=1", ".pat P4 O0=1", ".pat P5 O0=1",
    };

    for (int i = 0; i < USES; i++) {
        if (!p->used_at[i].line || p->set_up[i])
            continue;
        diag_error(p->d, "E0407", p->used_at[i], "`%.*s` is used but not set up", SPAN(p->used_at[i]));
        diag_help(p->d, "add a line such as `%s`", DIRECTIVES[i]);
    }
}

static void check_size(Parser *p)
{
    const ScProgram *prog = p->prog;
    int fit = sc_capacity(prog), sc = prog->sc;

    if (prog->state_count <= (size_t)fit)
        return;
    size_t extra = prog->state_count - (size_t)fit;
    const char *plural = extra == 1 ? "" : "s";
    diag_error(p->d, "E0301", prog->states[fit].label, "too many states: `sc%d` has %zu, but only %d fit", sc,
               prog->state_count, fit);
    diag_label(p->d, "this is the %d%s state", fit + 1, fit == SC_MAX_ROWS ? "rd" : "th");
    if (prog->base)
        diag_note(p->d, "`sc%d` borrows the other 8 from `sc%d`", sc - 1, sc);
    if (sc % 2 == 0 && prog->state_count <= SC_MAX_ROWS)
        diag_help(p->d, "remove %zu state%s, or %s`.split %d` to borrow %d rows from `sc%d`", extra, plural,
                  prog->split == SC_ROWS ? "add " : "change `.split 24` to ", prog->state_count <= 24 ? 24 : 32, prog->state_count <= 24 ? 8 : 16, sc + 1);
    else
        diag_help(p->d, "remove %zu state%s", extra, plural);
}

static void check_program(Parser *p)
{
    ScProgram *prog = p->prog;

    for (size_t i = 0; i < prog->state_count; i++) {
        ScState *s = &prog->states[i];
        bool known = resolve(p, s->t_label, &s->t);
        // `-> X` has the same label twice: report it once
        if (s->f_label.col == s->t_label.col)
            s->f = s->t;
        else
            known &= resolve(p, s->f_label, &s->f);
        if (known && s->disp_at.line)
            check_disp(p, s);
    }
    if (resolve(p, prog->entry_label, &prog->entry)) {
        char value[4];
        snprintf(value, sizeof value, "%u", prog->entry);
        set_field(p, "SEQ_CFG", ".ENTRY", CFG_SEQ, prog->entry, value, prog->entry_label);
    } else if (prog->base) {
        prog->entry = SC_BASE;
        set_field(p, "SEQ_CFG", ".ENTRY", CFG_SEQ, SC_BASE, "8", prog->base_at);
    }

    for (int k = 0; k < 2; k++) {
        uint8_t vector;
        char value[4];
        if (!resolve(p, p->vec_label[k], &vector))
            continue;
        snprintf(value, sizeof value, "%u", vector);
        set_field(p, k ? "PRE1" : "PRE0", ".VECTOR", CFG_PRE + k, (uint16_t)(vector << PRE_VECTOR_SHIFT),
                  value, p->vec_label[k]);
    }
    check_uses(p);

    check_size(p);
    if (prog->state_count == 0 && p->d->errors == p->errors_before) {
        diag_error(p->d, "E0302", prog->at, "the program has no states");
        diag_help(p->d, "a state looks like `RUN : T1P ? NEXT : RUN | T1.GO`");
    }

    // Defaults that are not 0: no compare event (0 would be one at count 0), 8-bit
    // words, and output k follows lane k mod lanes (§4.7)
    static const int COMPARE[] = { CFG_T1 + 1, CFG_T2 + 1 }, SHIFTER[] = { CFG_SA, CFG_SB };
    for (int k = 0; k < 2; k++) {
        if (!prog->cfg_at[COMPARE[k]].line)
            prog->cfg[COMPARE[k]] = 0xFFFF;
        if (!prog->cfg_at[SHIFTER[k]].line)
            prog->cfg[SHIFTER[k]] = 8 - 1;
    }
    for (int k = 0; k < SC_OUTPUTS; k++)
        if (!p->lane_set[k])
            prog->cfg[CFG_OUT + k] |= (uint16_t)(k % p->sa_lanes << 7);

    for (int k = 0; k < SC_OUTPUTS; k += 2) {
        uint16_t aux0 = prog->cfg[CFG_OUT + k] >> 2 & 7, aux1 = prog->cfg[CFG_OUT + k + 1] >> 2 & 7;
        if (aux0 != AUX_NPART || aux1 != AUX_NPART)
            continue;
        diag_warning(p->d, "W0203", prog->outputs[k + 1].at,
                     "`O%d` and `O%d` are each set to the inverse of the other", k, k + 1);
        diag_help(p->d, "use `aux=NPART` on only one of them");
    }
}

int sc_capacity(const ScProgram *prog)
{
    return prog->base ? SC_ROWS - prog->base : prog->split;
}

void sc_assemble(ScProgram *prog, const CoreSource *in, int sc, Diag *d)
{
    Parser p = { .prog = prog, .d = d, .sa_lanes = 1, .errors_before = d->errors };

    *prog = (ScProgram){ .at = in->at, .sc = sc, .split = SC_ROWS };
    for (int k = 0; k < SC_OUTPUTS; k++)
        prog->outputs[k].pad = -1;

    for (size_t i = 0; i < in->count; i++) {
        lex_start(&p.lx, in->lines[i].src, in->lines[i].line);
        if (p.lx.tok.kind == TOK_WORD && *span_text(p.lx.tok.at) == '.')
            parse_directive(&p);
        else
            parse_state(&p);
    }
    check_program(&p);
}

void sc_free(ScProgram *prog)
{
    free(prog->states);
    free(prog->fields);
    *prog = (ScProgram){0};
}

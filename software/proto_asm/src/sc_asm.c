// Sub-core source -> ScProgram: parsing and checks (assembler_design.md §4).

#include "sc_asm.h"

#include <errno.h>
#include <stdlib.h>
#include <string.h>

#include "lex.h"
#include "util.h"

typedef struct {
    ScProgram *prog;
    Diag      *d;
    Lexer      lx;
    Span       tmr_at[2], evu_at[4], shf_at[2];     // earlier directives, to find repeats
    bool       lane_set[SC_OUTPUTS];
    int        sa_lanes;
    struct {
        Span        at;
        const char *pin;
    }          names[SC_OUTPUTS + SC_EVENTS];       // every `name=` so far
    int        name_count;
} Parser;

// ---- Tokens

static const char *describe(const Token *tok)
{
    static char text[48];

    if (tok->kind == TOK_END)
        return "the end of the line";
    snprintf(text, sizeof text, "`%.*s`%s", tok->at.len > 40 ? 40 : (int)tok->at.len,
             span_text(tok->at), tok->at.len > 40 ? "..." : "");
    return text;
}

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
    diag_error(p->d, "E0101", p->lx.tok.at, "expected %s, found %s", expected, describe(&p->lx.tok));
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

// ---- Directives: `.name object key=value ...`

typedef enum { NUMBER, CHOICE, INPUT_PIN, OUTPUT_PIN, QUALIFIER, NAME } ParamKind;

typedef struct {
    const char        *key;
    ParamKind          kind;
    const char        *field;       // name in §4.11, after the object's prefix; NULL if not a field
    int                word, shift; // where it goes, relative to the object's first word
    int                min, max;    // NUMBER; stored as value - min
    const char *const *choices;     // CHOICE; stored as the position
    int                choice_count;
    uint16_t           enable;      // extra bits to set when the key is present
    const char        *enable_field;    // their name in §4.11, if they have their own
} Param;

typedef struct {
    bool set;
    int  value;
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
                      const char *value, size_t line)
{
    ScProgram *prog = p->prog;

    prog->cfg[word] |= bits;
    prog->cfg_line[word] = line;
    prog->fields = xrealloc(prog->fields, (prog->field_count + 1) * sizeof *prog->fields);
    ScField *f = &prog->fields[prog->field_count++];
    f->word = word;
    f->line = line;
    snprintf(f->name, sizeof f->name, "%s%s", object, field);
    snprintf(f->value, sizeof f->value, "%s", value);
}

// Read `key=value ...` to the end of the line. `object` is the prefix of the
// field names and `base` its first configuration word. After an error in one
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
            !expect_punct(p, '=', "`=` after the parameter name") ||
            !expect_word(p, "a value after `=`", &at))
            return false;

        int i = find_name(key, keys, (size_t)count);
        if (i < 0) {
            diag_error(p->d, "E0107", key, "`%s` has no parameter `%.*s`", object, SPAN(key));
            suggest(p, key, keys, (size_t)count);
            ok = false;
            if (accept_punct(p, ':') && !expect_word(p, "a value", &at))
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
        int value = 0, bits = 0, level = 0;
        char text[12];
        Span level_at;
        switch (param->kind) {
        case NUMBER:
            if (!read_number(p, at, param->min, param->max, param->key, &value)) {
                ok = false;
                continue;
            }
            bits = value - param->min;
            snprintf(text, sizeof text, "%d", value);
            break;
        case CHOICE:
            value = bits = find_name(at, param->choices, (size_t)param->choice_count);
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
            if (!is_label(at)) {
                diag_error(p->d, "E0109", at, "`%.*s` is not a valid name", SPAN(at));
                diag_help(p->d, "a name starts with a letter or `_` and has only letters, digits and `_`");
                ok = false;
                continue;
            }
            break;
        }
        values[i] = (Value){ true, value, at };
        if (param->enable_field)
            set_field(p, object, param->enable_field, base + param->word, param->enable, "1", at.line);
        if (param->field)
            set_field(p, object, param->field, base + param->word,
                      (uint16_t)(bits << param->shift | param->enable), text, at.line);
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
        diag_note(p->d, "the first one is on line %zu", earlier[i].line);
        diag_help(p->d, "put all its parameters on one line");
        return -1;
    }
    earlier[i] = at;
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
        diag_note(p->d, "it already names `%s` (line %zu)", p->names[i].pin, other.line);
        diag_help(p->d, "give each pin its own name");
        return;
    }
    p->names[p->name_count].at = at;
    p->names[p->name_count++].pin = pin;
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
    for (int i = 0; i < SC_OUTPUTS; i++) {
        if (prog->outputs[i].pad != pad)
            continue;
        diag_error(p->d, "E0201", v[OUT_PIN].at, "pin `%s` is driven by two outputs", SC_PADS[pad]);
        diag_label(p->d, "`%s` drives `%s` here", NAMES[k], SC_PADS[pad]);
        diag_note(p->d, "`%s` already drives `%s` (line %zu)", NAMES[i], SC_PADS[pad],
                  prog->outputs[i].pad_at.line);
        diag_help(p->d, "give each output its own pin: uo1 to uo7 or uio0 to uio7");
        return;
    }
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

static void parse_entry(Parser *p)
{
    ScProgram *prog = p->prog;
    Span at;

    if (!expect_label(p, "a label after `.entry`", &at) || !expect_end(p))
        return;
    if (prog->entry_label.line) {
        diag_error(p->d, "E0113", at, "`.entry` is given twice");
        diag_note(p->d, "the first one is on line %zu", prog->entry_label.line);
        return;
    }
    prog->entry_label = at;
}

static void parse_directive(Parser *p)
{
    static const char *const NAMES[] = {
        ".out", ".evu", ".tmr", ".shf", ".entry",
        // known, but not in this version
        ".cnt", ".match", ".pre", ".ext", ".disp", ".pat", ".tap", ".sbit", ".split", ".base",
        ".core", ".include",
    };
    static void (*const PARSE[])(Parser *) = { parse_out, parse_evu, parse_tmr, parse_shf, parse_entry };
    Span at = p->lx.tok.at;
    int i = find_name(at, NAMES, COUNT(NAMES));

    lex_next(&p->lx);
    if (i < 0) {
        diag_error(p->d, "E0102", at, "unknown directive `%.*s`", SPAN(at));
        suggest(p, at, NAMES, COUNT(NAMES));
    } else if (i >= (int)COUNT(PARSE)) {
        diag_error(p->d, "E0112", at, "`%s` is not supported yet", NAMES[i]);
        diag_note(p->d, "this version supports .out, .evu, .tmr, .shf and .entry");
    } else {
        PARSE[i](p);
    }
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
    if (op == OP_DISP) {
        diag_error(p->d, "E0112", at, "`DISP` is not supported yet");
        return false;
    }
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
        s->pe = true;
        return true;
    }
    if (at.len == 4 && memcmp(text, "PAT", 3) == 0 && text[3] >= '1' && text[3] <= '5') {
        diag_error(p->d, "E0112", at, "`%.*s` is not supported yet", SPAN(at));
        return false;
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
            diag_note(p->d, "it is first used on line %zu", prog->states[i].label.line);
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
            *number = (uint8_t)i;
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

static void check_program(Parser *p)
{
    ScProgram *prog = p->prog;

    for (size_t i = 0; i < prog->state_count; i++) {
        ScState *s = &prog->states[i];
        resolve(p, s->t_label, &s->t);
        // `-> X` has the same label twice: report it once
        if (s->f_label.col == s->t_label.col)
            s->f = s->t;
        else
            resolve(p, s->f_label, &s->f);
    }
    if (resolve(p, prog->entry_label, &prog->entry)) {
        char value[12];
        snprintf(value, sizeof value, "%u", prog->entry);
        set_field(p, "SEQ_CFG", ".ENTRY", CFG_SEQ, prog->entry, value, prog->entry_label.line);
    }

    if (prog->state_count > SC_ROWS) {
        size_t extra = prog->state_count - SC_ROWS;
        diag_error(p->d, "E0301", prog->states[SC_ROWS].label,
                   "too many states: `sc%d` has %zu, but only %d fit", prog->sc, prog->state_count, SC_ROWS);
        diag_label(p->d, "this is the %dth state", SC_ROWS + 1);
        diag_help(p->d, "remove %zu state%s", extra, extra == 1 ? "" : "s");
    } else if (prog->state_count == 0 && p->d->errors == 0) {
        Span top = { prog->src, 1, 0, 0 };
        diag_error(p->d, "E0302", top, "the program has no states");
        diag_help(p->d, "a state looks like `RUN : T1P ? NEXT : RUN | T1.GO`");
    }

    // An output follows lane k mod lanes unless the source says otherwise (§4.7)
    for (int k = 0; k < SC_OUTPUTS; k++)
        if (prog->outputs[k].at.line && !p->lane_set[k])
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

void sc_assemble(ScProgram *prog, const Source *src, int sc, Diag *d)
{
    Parser p = { .prog = prog, .d = d, .sa_lanes = 1 };

    *prog = (ScProgram){ .src = src, .sc = sc };
    for (int k = 0; k < SC_OUTPUTS; k++)
        prog->outputs[k].pad = -1;

    for (size_t line = 1; line <= src->line_count; line++) {
        lex_start(&p.lx, src, line);
        if (p.lx.tok.kind == TOK_END)
            continue;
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

// Chip -> Image, metadata and listing.

#include <stdlib.h>
#include <string.h>

#include "chip.h"
#include "crc32.h"
#include "util.h"
#include "version.h"

uint32_t sc_encode_state(const ScState *s)
{
    return (uint32_t)s->cond << 27 | (uint32_t)s->t << 22 | (uint32_t)s->f << 17 |
           (uint32_t)s->pe << 16 | (uint32_t)s->osel << 13 | (uint32_t)s->pop << 10 |
           (uint32_t)s->ops[0] << 5 | s->ops[1];
}

int sc_state_address(const ScProgram *prog, int number)
{
    bool own = number < SC_ROWS;

    return SC_WINDOW(own ? prog->sc : prog->sc + 1) + SC_PROG_BASE + 2 * (own ? number : number - SC_ROWS);
}

int sc_pad_driver(const ScProgram *prog, int pad)
{
    for (int k = 0; k < SC_OUTPUTS; k++)
        if (prog->outputs[k].pad == pad)
            return k;
    if (pad >= prog->tap_pad && pad < prog->tap_pad + prog->tap_count)
        return DRIVER_TAP + pad - prog->tap_pad;
    return -1;
}

Span sc_pad_at(const ScProgram *prog, int pad)
{
    int driver = sc_pad_driver(prog, pad);

    return driver < DRIVER_TAP ? prog->outputs[driver].pad_at : prog->tap_at;
}

// The sub-core that drives a pad, or NULL. Sets what in it does.
static const ScProgram *pad_program(const Chip *chip, int pad, int *driver)
{
    for (int i = 0; i < chip->count; i++)
        if ((*driver = sc_pad_driver(&chip->programs[i], pad)) >= 0)
            return &chip->programs[i];
    return NULL;
}

// PAD_CFG: [5:0] SRC, [7:6] MODE. SRC depends on the sub-core: 8 + 6n + k for
// output k, and 32 (sc0) or 40 (sc2) + the lane for a tap, which is push-pull.
static uint16_t pad_config(const ScProgram *prog, int driver)
{
    if (driver >= DRIVER_TAP)
        return (uint16_t)(32 + 4 * prog->sc + driver - DRIVER_TAP);
    return (uint16_t)((8 + 6 * prog->sc + driver) | prog->outputs[driver].mode << 6);
}

static void add_section(Image *img, ImageBlock block, ImageKind kind, int base,
                        const uint16_t *words, int count)
{
    if (!image_add_section(img, block, kind, (uint16_t)base, words, (uint16_t)count)) {
        fputs("error: out of memory\n", stderr);
        exit(1);
    }
}

static void add_line(StrBuf *json, bool first, Span at)
{
    str_add(json, "%s", first ? "" : ",");
    if (at.line)
        str_add(json, "[%d,%zu]", at.src->file->index, at.line);
    else
        str_add(json, "null");
}

static void add_label(StrBuf *json, Span label)
{
    str_add(json, "\"%.*s\"", SPAN(label));
}

// `,"name":"TX"`, or nothing if the source gives no name.
static void add_name(StrBuf *json, Span name)
{
    if (!name.line)
        return;
    str_add(json, ",\"name\":");
    add_label(json, name);
}

static void write_pins(StrBuf *json, const ScProgram *prog)
{
    static const char *const MODES[] = { "pp", "od" }, *const INITS[] = { "IDLE", "SA", "AUX", "Z" };
    const char *separator = "";

    for (int k = 0; k < SC_OUTPUTS; k++) {
        const ScOutput *out = &prog->outputs[k];
        if (!out->at.line)
            continue;
        str_add(json, "%s\"O%d\":{\"pad\":", separator, k);
        str_add(json, out->pad < 0 ? "null" : "\"%s\"", out->pad < 0 ? "" : SC_PADS[out->pad]);
        str_add(json, ",\"mode\":\"%s\",\"idle\":%u,\"init\":\"%s\"", MODES[out->mode], out->idle,
                INITS[out->init]);
        add_name(json, out->name);
        str_add(json, "}");
        separator = ",";
    }
    for (size_t i = 0; i < prog->field_count; i++) {
        const ScField *f = &prog->fields[i];
        bool event = f->word >= CFG_EVU && f->word < CFG_EVU + 4;
        if (!(event || f->word == CFG_SB) || !strstr(f->name, ".PIN"))
            continue;
        if (event) {
            str_add(json, "%s\"E%d\":{\"pin\":\"%s\"", separator, f->word - CFG_EVU, f->value);
            add_name(json, prog->event_names[f->word - CFG_EVU]);
            str_add(json, "}");
        } else {
            str_add(json, "%s\"SB\":{\"pin\":\"%s\"}", separator, f->value);
        }
        separator = ",";
    }
    if (prog->tap_count)
        str_add(json, "%s\"TAP\":{\"pad\":\"%s\",\"count\":%d}", separator, SC_PADS[prog->tap_pad],
                prog->tap_count);
}

static void write_symbols(StrBuf *json, const ScProgram *prog)
{
    for (size_t i = 0; i < prog->state_count; i++) {
        str_add(json, "%s", i ? "," : "");
        add_label(json, prog->states[i].label);
        str_add(json, ":%d", prog->base + (int)i);
    }
}

static void write_config(StrBuf *json, const ScProgram *prog)
{
    for (size_t i = 0; i < prog->field_count; i++) {
        const ScField *f = &prog->fields[i];
        bool number = strspn(f->value, "0123456789") == strlen(f->value);
        str_add(json, number ? "%s\"%s\":%s" : "%s\"%s\":\"%s\"", i ? "," : "", f->name, f->value);
    }
}

// Labels and `.equ` names: one namespace, in source order
static void write_main_symbols(StrBuf *json, const McProgram *prog)
{
    str_add(json, "\"main\":{");
    for (size_t i = 0; i < prog->symbol_count; i++) {
        str_add(json, "%s", i ? "," : "");
        add_label(json, prog->symbols[i].name);
        str_add(json, ":%d", (int)prog->symbols[i].number);
    }
    str_add(json, "}");
}

// `,"key":{"sc0":{...},"sc1":{...}}`, with "main" first if `main_too`
static void write_per_core(StrBuf *json, const Chip *chip, const char *key, bool main_too,
                           void (*write)(StrBuf *, const ScProgram *))
{
    str_add(json, ",\"%s\":{", key);
    if (main_too && chip->has_main)
        write_main_symbols(json, &chip->main);
    for (int i = 0; i < chip->count; i++) {
        str_add(json, "%s\"sc%d\":{", i || (main_too && chip->has_main) ? "," : "", chip->programs[i].sc);
        write(json, &chip->programs[i]);
        str_add(json, "}");
    }
    str_add(json, "}");
}

// The keys and their order are fixed by image_format.md §7. `lines` has one list per section.
static void write_metadata(const Chip *chip, const Diag *d, const char *lines, Image *img)
{
    const Program *source = chip->source;
    StrBuf json = {0};

    str_add(&json, "{\"tool\":{\"name\":\"proto-asm\",\"version\":\"%s\",\"commit\":\"%s\"}",
            PROTO_ASM_VERSION, PROTO_ASM_COMMIT);
    str_add(&json, ",\"sources\":[");
    for (size_t i = 0; i < source->file_count; i++) {
        const SourceFile *file = source->files[i];
        str_add(&json, "%s{\"file\":", i ? "," : "");
        str_add_json(&json, file->path);
        str_add(&json, ",\"size\":%zu,\"crc32\":\"0x%08x\"}", file->len,
                (unsigned)crc32_update(0, file->text, file->len));
    }
    // The main core starts at address 0, a sub-core at its entry state
    str_add(&json, "],\"target\":{\"cores\":[%s", chip->has_main ? "\"main\"" : "");
    for (int i = 0; i < chip->count; i++)
        str_add(&json, "%s\"sc%d\"", i || chip->has_main ? "," : "", chip->programs[i].sc);
    str_add(&json, "],\"entry\":{%s", chip->has_main ? "\"main\":0" : "");
    for (int i = 0; i < chip->count; i++)
        str_add(&json, "%s\"sc%d\":%u", i || chip->has_main ? "," : "", chip->programs[i].sc,
                chip->programs[i].entry);
    str_add(&json, "}},\"lines\":[%s]", lines);

    write_per_core(&json, chip, "symbols", true, write_symbols);
    write_per_core(&json, chip, "pins", false, write_pins);
    write_per_core(&json, chip, "config", false, write_config);

    str_add(&json, ",\"warnings\":[");
    for (size_t i = 0; i < d->warning_count; i++) {
        str_add(&json, "%s", i ? "," : "");
        str_add_json(&json, d->warnings[i]);
    }
    str_add(&json, "]}");

    if (!image_set_meta(img, json.text, json.len)) {
        fputs("error: out of memory\n", stderr);
        exit(1);
    }
    str_free(&json);
}

// Program rows `first` to `end` - 1 of one sub-core; states that do not exist are 0
static void add_rows(Image *img, const ScProgram *prog, int first, int end, StrBuf *lines)
{
    uint16_t words[2 * SC_ROWS] = {0};
    ImageBlock block = BLOCK_SC0 + prog->sc + first / SC_ROWS;

    str_add(lines, ",[");
    for (int number = first; number < end; number++) {
        int i = number - prog->base;
        bool used = i < (int)prog->state_count;
        uint32_t word = used ? sc_encode_state(&prog->states[i]) : 0;
        words[2 * (number - first)] = word & 0xFFFF;
        words[2 * (number - first) + 1] = word >> 16;
        for (int half = 0; half < 2; half++)
            add_line(lines, number == first && half == 0, used ? prog->states[i].label : (Span){0});
    }
    str_add(lines, "]");
    add_section(img, block, KIND_PROG, sc_state_address(prog, first), words, 2 * (end - first));
}

// The main core's SRAM, from address 0
static void add_main(Image *img, const McProgram *prog, StrBuf *lines)
{
    str_add(lines, "[");
    for (size_t i = 0; i < prog->item_count; i++)
        for (int k = 0; k < prog->items[i].count; k++)
            add_line(lines, i == 0 && k == 0, prog->items[i].at);
    str_add(lines, "]");
    add_section(img, BLOCK_MCU, KIND_SRAM, 0, prog->words, prog->size);
}

// Configuration and program of one sub-core
static void add_sub_core(Image *img, const ScProgram *prog, StrBuf *lines)
{
    uint8_t *split = &img->split[prog->sc / 2];

    if (prog->sc % 2 == 0)
        *split = (uint8_t)prog->split;
    else if (!*split)                   // the partner alone: its `.base` shows the split it is made for
        *split = prog->base ? 24 : 16;

    add_section(img, BLOCK_SC0 + prog->sc, KIND_CFG, SC_WINDOW(prog->sc) + SC_CFG_BASE, prog->cfg, SC_CFG_WORDS);
    str_add(lines, "%s[", lines->len ? "," : "");
    for (int i = 0; i < SC_CFG_WORDS; i++)
        add_line(lines, i == 0, prog->cfg_at[i]);
    str_add(lines, "]");

    add_rows(img, prog, prog->base, SC_ROWS, lines);
    if (prog->split > SC_ROWS)          // written to the partner
        add_rows(img, prog, SC_ROWS, prog->split, lines);
}

void chip_write_image(const Chip *chip, const Diag *d, Image *img)
{
    bool whole = chip->source->whole_chip;
    StrBuf lines = {0};

    *img = (Image){ .content = whole ? IMAGE_CHIP : IMAGE_ONE_CORE,
                    .target_sc = whole || chip->has_main ? IMAGE_NO_SC : (uint8_t)chip->programs[0].sc };
    if (chip->has_main)
        add_main(img, &chip->main, &lines);
    for (int i = 0; i < chip->count; i++)
        add_sub_core(img, &chip->programs[i], &lines);

    // Pads last, one section per run of neighbouring pads
    for (int pad = 0; pad < PAD_COUNT; pad++) {
        uint16_t words[PAD_COUNT];
        int count = 0, driver;
        const ScProgram *prog;
        while (pad + count < PAD_COUNT && (prog = pad_program(chip, pad + count, &driver))) {
            str_add(&lines, "%s", count ? "" : ",[");
            add_line(&lines, count == 0, sc_pad_at(prog, pad + count));
            words[count++] = pad_config(prog, driver);
        }
        if (!count)
            continue;
        str_add(&lines, "]");
        add_section(img, BLOCK_PIN, KIND_PAD, PAD_CFG_BASE + pad, words, count);
        pad += count;
    }

    write_metadata(chip, d, lines.text, img);
    str_free(&lines);
}

// "12", or "uart_tx.s:12" when there are several files
static const char *listing_place(const Chip *chip, Span at)
{
    static StrBuf text;

    text.len = 0;
    if (chip->source->file_count > 1)
        str_add(&text, "%s:", at.src->file->path);
    str_add(&text, "%zu", at.line);
    return text.text;
}

// The source line of `at`, without its comment and trailing blanks
static const char *code_of(Span at, int *len)
{
    size_t n;
    const char *line = source_line(at.src, at.line, &n);
    const char *comment = memchr(line, ';', n);

    if (comment)
        n = (size_t)(comment - line);
    while (n && (line[n - 1] == ' ' || line[n - 1] == '\t'))
        n--;
    *len = (int)n;
    return line;
}

static void list_main(const Chip *chip, const McProgram *prog, FILE *out)
{
    int width = 4;

    for (size_t i = 0; i < prog->item_count; i++) {
        int len = (int)strlen(listing_place(chip, prog->items[i].at));
        width = len > width ? len : width;
    }
    fprintf(out, "\nmain words (%d of %d)\n", prog->size, MC_WORDS);
    fprintf(out, "  address  word  %*s  source\n", width, "line");
    for (size_t i = 0; i < prog->item_count; i++) {
        const McItem *item = &prog->items[i];
        int len;
        const char *code = code_of(item->at, &len);
        for (int k = 0; k < item->count; k++) {
            int a = item->address + k;
            if (k == 0)
                fprintf(out, "  0x%03X    %04X  %*s  %.*s\n", a, prog->words[a], width,
                        listing_place(chip, item->at), len, code);
            else
                fprintf(out, "  0x%03X    %04X\n", a, prog->words[a]);
        }
    }
    if (!prog->symbol_count)
        return;
    fprintf(out, "\nmain names\n");
    for (size_t i = 0; i < prog->symbol_count; i++) {
        const McSymbol *s = &prog->symbols[i];
        fprintf(out, "  %-6s %-16.*s %6d  0x%04X\n", s->label ? "label" : ".equ", SPAN(s->name), (int)s->number,
                (unsigned)s->number & 0xFFFF);
    }
}

static void list_sub_core(const Chip *chip, const ScProgram *prog, FILE *out)
{
    int width = 5;

    for (size_t i = 0; i < prog->state_count; i++) {
        int len = (int)strlen(listing_place(chip, prog->states[i].label));
        width = len > width ? len : width;
    }

    fprintf(out, "\nsc%d states (%zu of %d)\n", prog->sc, prog->state_count, sc_capacity(prog));
    fprintf(out, "  no  address  word      cond   T   F  PE  OSEL POP  OPA     OPB     %*s  source\n", width,
            "line");
    for (size_t i = 0; i < prog->state_count; i++) {
        const ScState *s = &prog->states[i];
        int len;
        const char *line = code_of(s->label, &len);
        fprintf(out, "  %2d  0x%04X   %08X  %-5s %2u  %2u   %u   %u    %u    %-7s %-7s %*s  %.*s\n", prog->base + (int)i,
                (unsigned)sc_state_address(prog, prog->base + (int)i), (unsigned)sc_encode_state(s),
                s->t == s->f ? "-" : SC_CONDITIONS[s->cond], s->t, s->f, s->pe, s->osel, s->pop,
                SC_MICRO_OPS[s->ops[0]], SC_MICRO_OPS[s->ops[1]], width, listing_place(chip, s->label),
                len, line);
    }

    fprintf(out, "\nsc%d configuration (words not listed have their default)\n", prog->sc);
    for (int w = 0; w < SC_CFG_WORDS; w++) {
        if (!prog->cfg_at[w].line)
            continue;
        fprintf(out, "  0x%04X  %04X ", SC_WINDOW(prog->sc) + SC_CFG_BASE + w, prog->cfg[w]);
        for (size_t i = 0; i < prog->field_count; i++)
            if (prog->fields[i].word == w)
                fprintf(out, " %s=%s", prog->fields[i].name, prog->fields[i].value);
        fputc('\n', out);
    }
}

void chip_write_listing(const Chip *chip, FILE *out)
{
    fprintf(out, "proto-asm %s listing: %s\n", PROTO_ASM_VERSION, chip->source->files[0]->path);
    if (chip->has_main)
        list_main(chip, &chip->main, out);
    for (int i = 0; i < chip->count; i++)
        list_sub_core(chip, &chip->programs[i], out);

    if (!chip->count)
        return;
    fprintf(out, "\noutput pins\n");
    for (int pad = 0; pad < PAD_COUNT; pad++) {
        int k;
        const ScProgram *prog = pad_program(chip, pad, &k);
        if (!prog)
            continue;
        fprintf(out, "  0x%04X  %04X  %s driven by sc%d ", PAD_CFG_BASE + pad, pad_config(prog, k),
                SC_PADS[pad], prog->sc);
        if (k >= DRIVER_TAP)
            fprintf(out, "SA lane %d, push-pull\n", k - DRIVER_TAP);
        else
            fprintf(out, "O%d, %s\n", k, prog->outputs[k].mode ? "open-drain" : "push-pull");
    }
}

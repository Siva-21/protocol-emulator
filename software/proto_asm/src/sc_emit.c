// ScProgram -> Image, metadata and listing.

#include <stdlib.h>
#include <string.h>

#include "crc32.h"
#include "sc_asm.h"
#include "util.h"
#include "version.h"

uint32_t sc_encode_state(const ScState *s)
{
    return (uint32_t)s->cond << 27 | (uint32_t)s->t << 22 | (uint32_t)s->f << 17 |
           (uint32_t)s->pe << 16 | (uint32_t)s->osel << 13 | (uint32_t)s->pop << 10 |
           (uint32_t)s->ops[0] << 5 | s->ops[1];
}

// What drives a pad: 0-5 an output, 8-15 an SA lane through `.tap`, -1 nothing.
enum { DRIVER_TAP = 8 };

static int pad_driver(const ScProgram *prog, int pad)
{
    for (int k = 0; k < SC_OUTPUTS; k++)
        if (prog->outputs[k].pad == pad)
            return k;
    if (pad >= prog->tap_pad && pad < prog->tap_pad + prog->tap_count)
        return DRIVER_TAP + pad - prog->tap_pad;
    return -1;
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

static void add_line(StrBuf *json, bool first, size_t line)
{
    str_add(json, "%s", first ? "" : ",");
    if (line)
        str_add(json, "[0,%zu]", line);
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

// The keys and their order are fixed by image_format.md §7.
static void write_metadata(const ScProgram *prog, const Diag *d, const char *pad_lines, Image *img)
{
    static const char *const MODES[] = { "pp", "od" }, *const INITS[] = { "IDLE", "SA", "AUX", "Z" };
    const Source *src = prog->src;
    StrBuf json = {0};

    str_add(&json, "{\"tool\":{\"name\":\"proto-asm\",\"version\":\"%s\",\"commit\":\"%s\"}",
            PROTO_ASM_VERSION, PROTO_ASM_COMMIT);
    str_add(&json, ",\"sources\":[{\"file\":");
    str_add_json(&json, src->path);
    str_add(&json, ",\"size\":%zu,\"crc32\":\"0x%08x\"}]", src->len,
            (unsigned)crc32_update(0, src->text, src->len));
    str_add(&json, ",\"target\":{\"cores\":[\"sc%d\"],\"entry\":{\"sc%d\":%u}}", prog->sc, prog->sc,
            prog->entry);

    str_add(&json, ",\"lines\":[[");
    for (int i = 0; i < SC_CFG_WORDS; i++)
        add_line(&json, i == 0, prog->cfg_line[i]);
    str_add(&json, "],[");
    for (size_t i = 0; i < 2 * SC_ROWS; i++)
        add_line(&json, i == 0, i / 2 < prog->state_count ? prog->states[i / 2].label.line : 0);
    str_add(&json, "]%s]", pad_lines);

    str_add(&json, ",\"symbols\":{\"sc%d\":{", prog->sc);
    for (size_t i = 0; i < prog->state_count; i++) {
        str_add(&json, "%s", i ? "," : "");
        add_label(&json, prog->states[i].label);
        str_add(&json, ":%zu", i);
    }

    str_add(&json, "}},\"pins\":{\"sc%d\":{", prog->sc);
    const char *separator = "";
    for (int k = 0; k < SC_OUTPUTS; k++) {
        const ScOutput *out = &prog->outputs[k];
        if (!out->at.line)
            continue;
        str_add(&json, "%s\"O%d\":{\"pad\":", separator, k);
        str_add(&json, out->pad < 0 ? "null" : "\"%s\"", out->pad < 0 ? "" : SC_PADS[out->pad]);
        str_add(&json, ",\"mode\":\"%s\",\"idle\":%u,\"init\":\"%s\"", MODES[out->mode], out->idle,
                INITS[out->init]);
        add_name(&json, out->name);
        str_add(&json, "}");
        separator = ",";
    }
    for (size_t i = 0; i < prog->field_count; i++) {
        const ScField *f = &prog->fields[i];
        bool event = f->word >= CFG_EVU && f->word < CFG_EVU + 4;
        if (!(event || f->word == CFG_SB) || !strstr(f->name, ".PIN"))
            continue;
        if (event) {
            str_add(&json, "%s\"E%d\":{\"pin\":\"%s\"", separator, f->word - CFG_EVU, f->value);
            add_name(&json, prog->event_names[f->word - CFG_EVU]);
            str_add(&json, "}");
        } else {
            str_add(&json, "%s\"SB\":{\"pin\":\"%s\"}", separator, f->value);
        }
        separator = ",";
    }

    if (prog->tap_count)
        str_add(&json, "%s\"TAP\":{\"pad\":\"%s\",\"count\":%d}", separator, SC_PADS[prog->tap_pad],
                prog->tap_count);

    str_add(&json, "}},\"config\":{\"sc%d\":{", prog->sc);
    for (size_t i = 0; i < prog->field_count; i++) {
        const ScField *f = &prog->fields[i];
        bool number = strspn(f->value, "0123456789") == strlen(f->value);
        str_add(&json, number ? "%s\"%s\":%s" : "%s\"%s\":\"%s\"", i ? "," : "", f->name, f->value);
    }

    str_add(&json, "}},\"warnings\":[");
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

void sc_write_image(const ScProgram *prog, const Diag *d, Image *img)
{
    uint16_t rows[2 * SC_ROWS] = {0};
    ImageBlock block = BLOCK_SC0 + prog->sc;
    StrBuf pad_lines = {0};

    *img = (Image){ .content = IMAGE_ONE_CORE, .target_sc = (uint8_t)prog->sc };
    img->split[prog->sc / 2] = 16;

    for (size_t i = 0; i < prog->state_count; i++) {
        uint32_t word = sc_encode_state(&prog->states[i]);
        rows[2 * i] = word & 0xFFFF;
        rows[2 * i + 1] = word >> 16;
    }
    add_section(img, block, KIND_CFG, SC_WINDOW(prog->sc) + SC_CFG_BASE, prog->cfg, SC_CFG_WORDS);
    add_section(img, block, KIND_PROG, SC_WINDOW(prog->sc) + SC_PROG_BASE, rows, 2 * SC_ROWS);

    // Pads last, one section per run of neighbouring pads
    str_add(&pad_lines, "%s", "");
    for (int pad = 0; pad < PAD_COUNT; pad++) {
        uint16_t words[PAD_COUNT];
        int count = 0, k;
        while (pad + count < PAD_COUNT && (k = pad_driver(prog, pad + count)) >= 0) {
            str_add(&pad_lines, "%s", count ? "" : ",[");
            add_line(&pad_lines, count == 0, (k < DRIVER_TAP ? prog->outputs[k].pad_at : prog->tap_at).line);
            words[count++] = pad_config(prog, k);
        }
        if (!count)
            continue;
        str_add(&pad_lines, "]");
        add_section(img, BLOCK_PIN, KIND_PAD, PAD_CFG_BASE + pad, words, count);
        pad += count;
    }

    write_metadata(prog, d, pad_lines.text, img);
    str_free(&pad_lines);
}

void sc_write_listing(const ScProgram *prog, FILE *out)
{
    const Source *src = prog->src;

    fprintf(out, "proto-asm %s listing: %s on sc%d\n", PROTO_ASM_VERSION, src->path, prog->sc);

    fprintf(out, "\nstates (%zu of %d)\n", prog->state_count, SC_ROWS);
    fprintf(out, "  no  address  word      cond   T   F  PE  OSEL POP  OPA     OPB      line  source\n");
    for (size_t i = 0; i < prog->state_count; i++) {
        const ScState *s = &prog->states[i];
        size_t len;
        const char *line = source_line(src, s->label.line, &len);
        const char *comment = memchr(line, ';', len);
        if (comment)
            len = (size_t)(comment - line);
        while (len && (line[len - 1] == ' ' || line[len - 1] == '\t'))
            len--;
        fprintf(out, "  %2zu  0x%04X   %08X  %-5s %2u  %2u   %u   %u    %u    %-7s %-7s %5zu  %.*s\n", i,
                (unsigned)(SC_WINDOW(prog->sc) + SC_PROG_BASE + 2 * i), (unsigned)sc_encode_state(s),
                s->t == s->f ? "-" : SC_CONDITIONS[s->cond], s->t, s->f, s->pe, s->osel, s->pop,
                SC_MICRO_OPS[s->ops[0]], SC_MICRO_OPS[s->ops[1]], s->label.line, (int)len, line);
    }

    fprintf(out, "\nconfiguration (words not listed are 0)\n");
    for (int w = 0; w < SC_CFG_WORDS; w++) {
        if (!prog->cfg_line[w])
            continue;
        fprintf(out, "  0x%04X  %04X ", SC_WINDOW(prog->sc) + SC_CFG_BASE + w, prog->cfg[w]);
        for (size_t i = 0; i < prog->field_count; i++)
            if (prog->fields[i].word == w)
                fprintf(out, " %s=%s", prog->fields[i].name, prog->fields[i].value);
        fputc('\n', out);
    }

    fprintf(out, "\noutput pins\n");
    for (int pad = 0; pad < PAD_COUNT; pad++) {
        int k = pad_driver(prog, pad);
        if (k < 0)
            continue;
        fprintf(out, "  0x%04X  %04X  %s driven by ", PAD_CFG_BASE + pad, pad_config(prog, k), SC_PADS[pad]);
        if (k >= DRIVER_TAP)
            fprintf(out, "SA lane %d, push-pull\n", k - DRIVER_TAP);
        else
            fprintf(out, "O%d, %s\n", k, prog->outputs[k].mode ? "open-drain" : "push-pull");
    }
}

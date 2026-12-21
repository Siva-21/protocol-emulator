#include "chip.h"

#include "util.h"

// Output pins that nothing drives, for a help line.
static void help_free_pins(const Chip *chip, Diag *d)
{
    enum { SHOWN = 4 };
    StrBuf list = {0};
    int found = 0;

    for (int pad = 0; pad < PAD_COUNT; pad++) {
        bool used = false;
        for (int i = 0; i < chip->count; i++)
            used |= sc_pad_driver(&chip->programs[i], pad) >= 0;
        if (used || ++found > SHOWN)
            continue;
        str_add(&list, "%s%s", found > 1 ? ", " : "", SC_PADS[pad]);
    }
    if (found)
        diag_help(d, "give each sub-core its own pin; free output pins: %s%s", list.text,
                  found > SHOWN ? ", ..." : "");
    else
        diag_help(d, "give each sub-core its own pin");
    str_free(&list);
}

static bool same_place(Span a, Span b)
{
    return a.src == b.src && a.line == b.line && a.col == b.col;
}

// Two sub-cores driving one pin. Two `.tap` ranges can share many pins: one error is enough.
static void check_pins(const Chip *chip, Diag *d)
{
    Span last = {0}, last_earlier = {0};

    for (int pad = 0; pad < PAD_COUNT; pad++) {
        const ScProgram *owner = NULL;
        for (int i = 0; i < chip->count; i++) {
            const ScProgram *prog = &chip->programs[i];
            if (sc_pad_driver(prog, pad) < 0)
                continue;
            if (!owner) {
                owner = prog;
                continue;
            }
            Span at = sc_pad_at(prog, pad), earlier = sc_pad_at(owner, pad);
            if (same_place(at, last) && same_place(earlier, last_earlier))
                continue;
            last = at;
            last_earlier = earlier;
            diag_error(d, "E0201", at, "pin `%s` is driven by two sub-cores", SC_PADS[pad]);
            diag_label(d, "`sc%d` drives `%s` here", prog->sc, SC_PADS[pad]);
            diag_note(d, "`sc%d` already drives `%s` (%s)", owner->sc, SC_PADS[pad], span_place(earlier, at));
            help_free_pins(chip, d);
        }
    }
}

// The two sub-cores of a pair must not use the same program rows.
static void check_pairs(const Chip *chip, Diag *d)
{
    for (int i = 0; i + 1 < chip->count; i++) {
        const ScProgram *master = &chip->programs[i], *partner = master + 1;
        if (master->sc % 2 || partner->sc != master->sc + 1 || master->split == SC_ROWS)
            continue;
        if (master->split == SC_MAX_ROWS) {
            diag_error(d, "E0304", partner->at, "`sc%d` has no program space left", partner->sc);
            diag_note(d, "`sc%d` borrows all of it with `.split 32` (%s)", master->sc,
                      span_place(master->split_at, partner->at));
            if (master->state_count <= 24 && partner->state_count <= SC_BASE)
                diag_help(d, "use `.split 24` on `sc%d` and `.base 8` on `sc%d`: both programs fit", master->sc,
                          partner->sc);
            else
                diag_help(d, "move one of the programs to the other pair, sc%d and sc%d", 2 - master->sc,
                          3 - master->sc);
        } else if (!partner->base) {
            diag_error(d, "E0304", partner->at, "`sc%d` must start at state 8", partner->sc);
            diag_note(d, "`sc%d` borrows states 0 to 7 with `.split 24` (%s)", master->sc,
                      span_place(master->split_at, partner->at));
            diag_help(d, "add `.base 8` to `sc%d`; it then has room for 8 states", partner->sc);
        }
    }
}

void chip_assemble(Chip *chip, const Program *source, Diag *d)
{
    McSubCores subcores = { .whole_chip = source->whole_chip };

    *chip = (Chip){ .source = source };
    // Sub-cores first: the main core can use their labels
    for (int sc = 0; sc < SC_COUNT; sc++) {
        const CoreSource *core = &source->cores[CORE_SC0 + sc];
        int errors = d->errors;
        subcores.in_source[sc] = core->at.line > 0;
        subcores.broken[sc] = core->incomplete;
        if (!core->at.line || core->incomplete)
            continue;
        subcores.programs[sc] = &chip->programs[chip->count];
        sc_assemble(&chip->programs[chip->count++], core, sc, d);
        subcores.broken[sc] = d->errors > errors;
    }
    const CoreSource *main_core = &source->cores[CORE_MAIN];
    if (main_core->at.line && !main_core->incomplete) {
        chip->has_main = true;
        mc_assemble(&chip->main, main_core, &subcores, d);
    }
    // Only for cores that are correct: one mistake must not cause several messages
    if (!d->errors) {
        check_pairs(chip, d);
        check_pins(chip, d);
    }
}

void chip_free(Chip *chip)
{
    for (int i = 0; i < chip->count; i++)
        sc_free(&chip->programs[i]);
    mc_free(&chip->main);
    *chip = (Chip){0};
}

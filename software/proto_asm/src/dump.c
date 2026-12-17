#include "image.h"

static const char *const BLOCK_NAMES[BLOCK_COUNT] = { "main", "sc0", "sc1", "sc2", "sc3", "pin" };
static const char *const KIND_NAMES[KIND_COUNT]   = { "sram", "prog", "cfg", "pad" };

void image_dump(const Image *img, FILE *out)
{
    if (img->content == IMAGE_CHIP)
        fprintf(out, "content   chip\n");
    else if (img->target_sc == IMAGE_NO_SC)
        fprintf(out, "content   one core: main\n");
    else
        fprintf(out, "content   one core: sc%u\n", img->target_sc);
    for (int pair = 0; pair < 2; pair++)
        if (img->split[pair])
            fprintf(out, "split     sc%d/sc%d: %u\n", 2 * pair, 2 * pair + 1, img->split[pair]);
    fprintf(out, "sections  %zu\n", img->section_count);

    for (size_t i = 0; i < img->section_count; i++) {
        const ImageSection *s = &img->sections[i];
        fprintf(out, "\n[%zu] %s %s, %u word%s\n", i, BLOCK_NAMES[s->block], KIND_NAMES[s->kind],
                s->count, s->count == 1 ? "" : "s");
        for (unsigned w = 0; w < s->count; w++) {
            if (w % 8 == 0)
                fprintf(out, "  0x%04X:", s->base + w);
            fprintf(out, " %04X", s->words[w]);
            if (w % 8 == 7 || w + 1 == s->count)
                fputc('\n', out);
        }
    }

    if (img->meta) {
        fprintf(out, "\nmetadata, %zu bytes\n", img->meta_len);
        fwrite(img->meta, 1, img->meta_len, out);
        fputc('\n', out);
    }
}

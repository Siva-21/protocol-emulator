#include "image.h"

#include <stdarg.h>
#include <stdlib.h>
#include <string.h>

#include "crc32.h"

#define SECTION_ENTRY_SIZE 8
#define CRC_OFFSET         28
#define FLAG_META          0x0001

static const uint8_t MAGIC[4] = { 'K', 'M', 'S', 'S' };

static bool fail(ImageError *err, const char *fmt, ...)
{
    va_list ap;

    va_start(ap, fmt);
    vsnprintf(err->text, sizeof err->text, fmt, ap);
    va_end(ap);
    return false;
}

// The file is little-endian whatever the host is.
static void put16(uint8_t *p, uint16_t v) { p[0] = v & 0xFF; p[1] = v >> 8; }
static void put32(uint8_t *p, uint32_t v) { put16(p, v & 0xFFFF); put16(p + 2, v >> 16); }
static uint16_t get16(const uint8_t *p) { return (uint16_t)(p[0] | p[1] << 8); }
static uint32_t get32(const uint8_t *p) { return get16(p) | (uint32_t)get16(p + 2) << 16; }

// Header, section table and words, with the crc32 field itself taken as 0 (§6).
static uint32_t image_crc(const uint8_t *data, size_t words_end)
{
    static const uint8_t zero[4];
    uint32_t crc = crc32_update(0, data, CRC_OFFSET);

    crc = crc32_update(crc, zero, sizeof zero);
    return crc32_update(crc, data + CRC_OFFSET + 4, words_end - CRC_OFFSET - 4);
}

void image_free(Image *img)
{
    for (size_t i = 0; i < img->section_count; i++)
        free(img->sections[i].words);
    free(img->sections);
    free(img->meta);
    *img = (Image){0};
}

bool image_add_section(Image *img, ImageBlock block, ImageKind kind, uint16_t base,
                       const uint16_t *words, uint16_t count)
{
    ImageSection *sections = realloc(img->sections, (img->section_count + 1) * sizeof *sections);
    if (!sections)
        return false;
    img->sections = sections;

    uint16_t *copy = malloc(count ? count * sizeof *copy : 1);
    if (!copy)
        return false;
    if (count)
        memcpy(copy, words, count * sizeof *copy);

    sections[img->section_count++] = (ImageSection){
        .block = block, .kind = kind, .base = base, .count = count, .words = copy,
    };
    return true;
}

bool image_set_meta(Image *img, const char *json, size_t len)
{
    char *copy = malloc(len ? len : 1);
    if (!copy)
        return false;
    memcpy(copy, json, len);
    free(img->meta);
    img->meta = copy;
    img->meta_len = len;
    return true;
}

// Rules 6 and 7 of §9, shared by the writer and the reader.
static bool check_fields(const Image *img, ImageError *err)
{
    if (img->content != IMAGE_ONE_CORE && img->content != IMAGE_CHIP)
        return fail(err, "unknown content code %u", img->content);
    if (img->target_sc != IMAGE_NO_SC && (img->content == IMAGE_CHIP || img->target_sc > 3))
        return fail(err, "target_sc %u does not fit content %u", img->target_sc, img->content);
    for (int pair = 0; pair < 2; pair++) {
        uint8_t split = img->split[pair];
        if (split != 0 && split != 16 && split != 24 && split != 32)
            return fail(err, "unknown split %u for sc%d/sc%d", split, 2 * pair, 2 * pair + 1);
    }

    for (size_t i = 0; i < img->section_count; i++) {
        const ImageSection *s = &img->sections[i];
        if (s->block >= BLOCK_COUNT)
            return fail(err, "section %zu: unknown block code %u", i, s->block);
        if (s->kind >= KIND_COUNT)
            return fail(err, "section %zu: unknown kind code %u", i, s->kind);
        if (s->count == 0)
            return fail(err, "section %zu: no words", i);
        if ((uint32_t)s->base + s->count > 0x10000)
            return fail(err, "section %zu: runs past address 0xFFFF", i);
    }
    return true;
}

bool image_encode(const Image *img, uint8_t **out, size_t *out_len, ImageError *err)
{
    if (img->section_count == 0 || img->section_count > UINT16_MAX)
        return fail(err, "an Image needs 1 to 65535 sections, not %zu", img->section_count);
    if (!check_fields(img, err))
        return false;

    size_t word_count = 0;
    for (size_t i = 0; i < img->section_count; i++)
        word_count += img->sections[i].count;

    size_t words_at  = IMAGE_HEADER_SIZE + SECTION_ENTRY_SIZE * img->section_count;
    size_t words_end = words_at + 2 * word_count;
    size_t len       = words_end + (img->meta ? img->meta_len : 0);
    if (len < words_end || len > UINT32_MAX)
        return fail(err, "the Image is larger than 4 GiB");

    uint8_t *buf = calloc(1, len);
    if (!buf)
        return fail(err, "out of memory");

    memcpy(buf, MAGIC, sizeof MAGIC);
    put16(buf + 4, IMAGE_FORMAT_VERSION);
    put16(buf + 6, IMAGE_HEADER_SIZE);
    put16(buf + 8, img->meta ? FLAG_META : 0);
    put16(buf + 10, (uint16_t)img->section_count);
    buf[12] = img->content;
    buf[13] = img->target_sc;
    buf[14] = img->split[0];
    buf[15] = img->split[1];
    put32(buf + 16, (uint32_t)word_count);
    if (img->meta) {
        put32(buf + 20, (uint32_t)words_end);
        put32(buf + 24, (uint32_t)img->meta_len);
        memcpy(buf + words_end, img->meta, img->meta_len);
    }

    uint8_t *entry = buf + IMAGE_HEADER_SIZE;
    uint8_t *word  = buf + words_at;
    for (size_t i = 0; i < img->section_count; i++, entry += SECTION_ENTRY_SIZE) {
        const ImageSection *s = &img->sections[i];
        entry[0] = s->block;
        entry[1] = s->kind;
        put16(entry + 2, s->base);
        put16(entry + 4, s->count);
        for (size_t w = 0; w < s->count; w++, word += 2)
            put16(word, s->words[w]);
    }

    put32(buf + CRC_OFFSET, image_crc(buf, words_end));
    *out = buf;
    *out_len = len;
    return true;
}

static bool decode(Image *img, const uint8_t *data, size_t len, ImageError *err)
{
    // Sizes first, so that nothing below reads past the end (rules 1 to 4)
    if (len < sizeof MAGIC || memcmp(data, MAGIC, sizeof MAGIC) != 0)
        return fail(err, "not an Image file (it does not start with \"KMSS\")");
    if (len < IMAGE_HEADER_SIZE)
        return fail(err, "the file is cut off inside the header");
    if (get16(data + 4) != IMAGE_FORMAT_VERSION)
        return fail(err, "format version %u is not supported (this tool reads version %d)",
                    get16(data + 4), IMAGE_FORMAT_VERSION);

    size_t header_size   = get16(data + 6);
    size_t section_count = get16(data + 10);
    size_t words_at      = header_size + SECTION_ENTRY_SIZE * section_count;
    if (header_size < IMAGE_HEADER_SIZE)
        return fail(err, "header size %zu is too small", header_size);
    if (words_at > len)
        return fail(err, "the file is cut off inside the section table");

    uint64_t word_count = 0;
    for (size_t i = 0; i < section_count; i++)
        word_count += get16(data + header_size + SECTION_ENTRY_SIZE * i + 4);
    if (section_count == 0 || word_count != get32(data + 16))
        return fail(err, "damaged file: the section table does not match the header");
    if (2 * word_count > len - words_at)
        return fail(err, "the file is cut off inside the word data");
    size_t words_end = words_at + 2 * (size_t)word_count;

    // Rule 5
    uint32_t stored = get32(data + CRC_OFFSET), actual = image_crc(data, words_end);
    if (stored != actual)
        return fail(err, "damaged file: CRC32 is 0x%08X, expected 0x%08X", (unsigned)actual,
                    (unsigned)stored);

    // Rules 6 and 7
    uint16_t flags = get16(data + 8);
    if (flags & ~FLAG_META)
        return fail(err, "unknown flags 0x%04X", flags);
    img->content   = data[12];
    img->target_sc = data[13];
    img->split[0]  = data[14];
    img->split[1]  = data[15];

    const uint8_t *word = data + words_at;
    for (size_t i = 0; i < section_count; i++) {
        const uint8_t *entry = data + header_size + SECTION_ENTRY_SIZE * i;
        uint16_t count = get16(entry + 4);
        if (get16(entry + 6) != 0)
            return fail(err, "section %zu: reserved field is not 0", i);
        if (!image_add_section(img, entry[0], entry[1], get16(entry + 2), NULL, 0))
            return fail(err, "out of memory");

        ImageSection *s = &img->sections[i];
        uint16_t *words = realloc(s->words, count ? count * sizeof *words : 1);
        if (!words)
            return fail(err, "out of memory");
        s->words = words;
        s->count = count;
        for (size_t w = 0; w < count; w++, word += 2)
            words[w] = get16(word);
    }
    if (!check_fields(img, err))
        return false;

    // Rule 8
    size_t meta_offset = get32(data + 20), meta_len = get32(data + 24);
    if (flags & FLAG_META) {
        if (meta_offset != words_end || meta_len != len - words_end)
            return fail(err, "the metadata is cut off or in the wrong place");
        if (!image_set_meta(img, (const char *)data + words_end, meta_len))
            return fail(err, "out of memory");
    } else if (meta_offset != 0 || meta_len != 0 || len != words_end) {
        return fail(err, "unexpected data after the words");
    }
    return true;
}

bool image_decode(Image *img, const uint8_t *data, size_t len, ImageError *err)
{
    *img = (Image){0};
    if (decode(img, data, len, err))
        return true;
    image_free(img);
    return false;
}

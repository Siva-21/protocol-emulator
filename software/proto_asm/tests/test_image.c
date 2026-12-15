// Tests for the Image writer and reader. Writes the example Image to argv[1].

#include <stdlib.h>
#include <string.h>

#include "crc32.h"
#include "image.h"

static int failures;

#define CHECK(cond) \
    ((cond) ? (void)0 : (void)(failures++, printf("%s:%d: failed: %s\n", __FILE__, __LINE__, #cond)))

static const char META[] = "{\"symbols\":{\"sc0\":{\"GO\":0,\"RUN\":1}}}";

// The shape of the example in image_format.md §11. Only a few words are set:
// encoding real programs is not part of this step.
static Image example(bool with_meta)
{
    Image img = { .content = IMAGE_ONE_CORE, .target_sc = 0, .split = { 16, 0 } };
    uint16_t cfg[34] = { 433, 0, 1 }, prog[32] = { 0x1234, 0xABCD }, pad[1] = { 8 };

    CHECK(image_add_section(&img, BLOCK_SC0, KIND_CFG, 0x1010, cfg, 34));
    CHECK(image_add_section(&img, BLOCK_SC0, KIND_PROG, 0x1040, prog, 32));
    CHECK(image_add_section(&img, BLOCK_PIN, KIND_PAD, 0x1801, pad, 1));
    if (with_meta)
        CHECK(image_set_meta(&img, META, strlen(META)));
    return img;
}

static uint8_t *encode(const Image *img, size_t *len)
{
    uint8_t *buf = NULL;
    ImageError err = {{0}};

    if (!image_encode(img, &buf, len, &err)) {
        printf("encode: %s\n", err.text);
        exit(1);
    }
    return buf;
}

static bool decodes(const uint8_t *data, size_t len, ImageError *err)
{
    Image img;
    // An exact-size copy, so the sanitizer sees any read past the end
    uint8_t *copy = malloc(len ? len : 1);
    memcpy(copy, data, len);
    bool ok = image_decode(&img, copy, len, err);
    free(copy);
    image_free(&img);
    return ok;
}

// Recompute the CRC after a deliberate change, to reach the checks behind it.
static void fix_crc(uint8_t *data, size_t words_end)
{
    memset(data + 28, 0, 4);
    uint32_t crc = crc32_update(0, data, words_end);
    for (int i = 0; i < 4; i++)
        data[28 + i] = crc >> (8 * i) & 0xFF;
}

static void test_crc(void)
{
    CHECK(crc32_update(0, "123456789", 9) == 0xCBF43926);
    CHECK(crc32_update(crc32_update(0, "1234", 4), "56789", 5) == 0xCBF43926);
}

static void test_layout(const char *path)
{
    static const uint8_t expected[56] = {
        'K', 'M', 'S', 'S', 1, 0, 32, 0, 1, 0, 3, 0, 1, 0, 16, 0,
        67, 0, 0, 0, 190, 0, 0, 0, sizeof META - 1, 0, 0, 0, 0, 0, 0, 0,
        1, 2, 0x10, 0x10, 34, 0, 0, 0,
        1, 1, 0x40, 0x10, 32, 0, 0, 0,
        5, 3, 0x01, 0x18, 1, 0, 0, 0,
    };
    Image img = example(true);
    size_t len;
    uint8_t *data = encode(&img, &len);

    CHECK(len == 190 + strlen(META));
    CHECK(memcmp(data, expected, 28) == 0);             // header up to the CRC
    CHECK(memcmp(data + 32, expected + 32, 24) == 0);   // section table
    CHECK(data[56] == 0xB1 && data[57] == 0x01);        // 433, low byte first
    CHECK(memcmp(data + 190, META, strlen(META)) == 0);

    if (path) {
        FILE *f = fopen(path, "wb");
        CHECK(f && fwrite(data, 1, len, f) == len);
        CHECK(f && fclose(f) == 0);
    }
    free(data);
    image_free(&img);
}

static void test_round_trip(bool with_meta)
{
    Image img = example(with_meta), back;
    ImageError err;
    size_t len, len2;
    uint8_t *data = encode(&img, &len);

    CHECK(image_decode(&back, data, len, &err));
    CHECK(back.section_count == 3 && back.sections[1].words[1] == 0xABCD);
    uint8_t *data2 = encode(&back, &len2);
    CHECK(len == len2 && memcmp(data, data2, len) == 0);

    free(data);
    free(data2);
    image_free(&img);
    image_free(&back);
}

static void test_damage(void)
{
    Image img = example(true);
    ImageError err;
    size_t len;
    uint8_t *data = encode(&img, &len);

    // Any single flipped bit in the header, table or words
    for (size_t bit = 0; bit < 190 * 8; bit++) {
        data[bit / 8] ^= 1 << bit % 8;
        CHECK(!decodes(data, len, &err));
        data[bit / 8] ^= 1 << bit % 8;
    }
    // Any shorter or longer file
    for (size_t cut = 0; cut < len; cut++)
        CHECK(!decodes(data, cut, &err));
    uint8_t *longer = calloc(1, len + 1);
    memcpy(longer, data, len);
    CHECK(!decodes(longer, len + 1, &err));
    CHECK(decodes(data, len, &err));

    free(longer);
    free(data);
    image_free(&img);
}

// Files with a correct CRC that still break a rule of §9
static void test_rules(void)
{
    static const struct { int offset, value; const char *message; } cases[] = {
        {  4, 2,    "format version" },
        {  6, 31,   "header size" },
        {  8, 3,    "unknown flags" },
        {  8, 0,    "unexpected data" },
        { 12, 3,    "unknown content" },
        { 12, 2,    "does not fit content" },
        { 13, 4,    "does not fit content" },
        { 14, 17,   "unknown split" },
        { 15, 8,    "unknown split" },
        { 20, 0,    "wrong place" },
        { 32, 6,    "unknown block" },
        { 33, 4,    "unknown kind" },
        { 36, 35,   "does not match" },
        { 38, 1,    "reserved" },
    };
    Image img = example(true);
    size_t len;
    uint8_t *data = encode(&img, &len);

    for (size_t i = 0; i < sizeof cases / sizeof *cases; i++) {
        ImageError err = {{0}};
        uint8_t saved = data[cases[i].offset];
        data[cases[i].offset] = (uint8_t)cases[i].value;
        fix_crc(data, 190);
        bool ok = decodes(data, len, &err);
        if (ok || !strstr(err.text, cases[i].message)) {
            failures++;
            printf("rule case %zu: expected \"%s\", got \"%s\"\n", i, cases[i].message, ok ? "no error" : err.text);
        }
        data[cases[i].offset] = saved;
    }
    free(data);
    image_free(&img);
}

static void test_encode_rejects(void)
{
    Image img = {0};
    ImageError err;
    uint8_t *data;
    size_t len;

    img.content = IMAGE_CHIP;
    img.target_sc = IMAGE_NO_SC;
    CHECK(!image_encode(&img, &data, &len, &err));      // no sections
    CHECK(image_add_section(&img, BLOCK_MCU, KIND_SRAM, 0xFFFF, (uint16_t[]){ 1, 2 }, 2));
    CHECK(!image_encode(&img, &data, &len, &err));      // past 0xFFFF
    image_free(&img);
}

int main(int argc, char **argv)
{
    test_crc();
    test_layout(argc > 1 ? argv[1] : NULL);
    test_round_trip(true);
    test_round_trip(false);
    test_damage();
    test_rules();
    test_encode_rejects();
    printf("%s\n", failures ? "FAIL" : "PASS");
    return failures != 0;
}

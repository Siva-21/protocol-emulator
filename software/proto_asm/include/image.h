#ifndef IMAGE_H
#define IMAGE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

// The Image: what proto-asm produces and a loader reads. The file format is
// defined in software/docs/image_format.md; section numbers below refer to it.

#define IMAGE_FORMAT_VERSION 1
#define IMAGE_HEADER_SIZE    32
#define IMAGE_NO_SC          0xFF

// Header field `content` (§3)
enum { IMAGE_ONE_CORE = 1, IMAGE_CHIP = 2 };

// Section codes (§4)
typedef enum { BLOCK_MCU, BLOCK_SC0, BLOCK_SC1, BLOCK_SC2, BLOCK_SC3, BLOCK_PIN, BLOCK_COUNT } ImageBlock;
typedef enum { KIND_SRAM, KIND_PROG, KIND_CFG, KIND_PAD, KIND_COUNT } ImageKind;

// `count` words, written to base, base + 1, ...
typedef struct {
    uint8_t   block;
    uint8_t   kind;
    uint16_t  base;
    uint16_t  count;
    uint16_t *words;
} ImageSection;

typedef struct {
    uint8_t       content;
    uint8_t       target_sc;
    uint8_t       split[2];     // pairs sc0/sc1 and sc2/sc3: 16, 24, 32, or 0 if not in the Image
    ImageSection *sections;
    size_t        section_count;
    char         *meta;         // JSON text, not NUL-terminated; NULL if none
    size_t        meta_len;
} Image;

typedef struct {
    char text[160];
} ImageError;

// An empty Image is all zeros: Image img = {0};
void image_free(Image *img);

// Both copy their input and return false when out of memory.
bool image_add_section(Image *img, ImageBlock block, ImageKind kind, uint16_t base,
                       const uint16_t *words, uint16_t count);
bool image_set_meta(Image *img, const char *json, size_t len);

// Image -> file bytes. The caller frees *out.
bool image_encode(const Image *img, uint8_t **out, size_t *out_len, ImageError *err);

// File bytes -> Image, with every check of §9. On failure *img is empty.
bool image_decode(Image *img, const uint8_t *data, size_t len, ImageError *err);

// Print an Image as text (--dump).
void image_dump(const Image *img, FILE *out);

#endif

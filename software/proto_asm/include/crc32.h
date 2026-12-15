#ifndef CRC32_H
#define CRC32_H

#include <stddef.h>
#include <stdint.h>

// CRC-32 as used by zlib and Ethernet (image_format.md §6). Start with crc = 0;
// pass the previous result to continue over several buffers.
uint32_t crc32_update(uint32_t crc, const void *data, size_t len);

#endif

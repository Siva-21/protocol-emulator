// proto-asm: assembler for the Protocol Emulator sub-cores and main core.
// So far it only reads and prints Images; assembling comes next.

#include <errno.h>
#include <getopt.h>
#include <stdlib.h>
#include <string.h>

#include "image.h"

static void usage(FILE *out)
{
    fputs("usage: proto-asm --dump <image>   print an Image file as text\n"
          "       proto-asm --help\n", out);
}

static uint8_t *read_file(const char *path, size_t *len)
{
    FILE *f = fopen(path, "rb");
    if (!f)
        return NULL;

    uint8_t *buf = NULL;
    size_t size = 0, used = 0, got;
    do {
        if (used == size) {
            size = size ? 2 * size : 4096;
            uint8_t *bigger = realloc(buf, size);
            if (!bigger)
                goto error;
            buf = bigger;
        }
        got = fread(buf + used, 1, size - used, f);
        used += got;
    } while (got > 0);
    if (ferror(f))
        goto error;

    fclose(f);
    *len = used;
    return buf;

error:;
    int saved = errno;
    free(buf);
    fclose(f);
    errno = saved;
    return NULL;
}

static int dump(const char *path)
{
    size_t len;
    uint8_t *data = read_file(path, &len);
    if (!data) {
        fprintf(stderr, "error: cannot read `%s`: %s\n", path, strerror(errno));
        return 1;
    }

    Image img;
    ImageError err;
    bool ok = image_decode(&img, data, len, &err);
    free(data);
    if (!ok) {
        fprintf(stderr, "error: `%s`: %s\n", path, err.text);
        return 1;
    }
    image_dump(&img, stdout);
    image_free(&img);
    if (fflush(stdout) != 0) {
        fprintf(stderr, "error: cannot write the output: %s\n", strerror(errno));
        return 1;
    }
    return 0;
}

int main(int argc, char **argv)
{
    static const struct option options[] = {
        { "dump", required_argument, NULL, 'd' },
        { "help", no_argument,       NULL, 'h' },
        { 0 },
    };
    const char *dump_path = NULL;
    int opt;

    while ((opt = getopt_long(argc, argv, "h", options, NULL)) != -1) {
        switch (opt) {
        case 'd': dump_path = optarg; break;
        case 'h': usage(stdout); return 0;
        default:  usage(stderr); return 2;
        }
    }
    if (optind < argc) {
        fprintf(stderr, "error: cannot assemble `%s`: assembling is not implemented yet\n", argv[optind]);
        return 2;
    }
    if (!dump_path) {
        usage(stderr);
        return 2;
    }
    return dump(dump_path);
}

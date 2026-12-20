// proto-asm: assembler for the Protocol Emulator.

#include <errno.h>
#include <getopt.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#include "chip.h"
#include "diag.h"
#include "image.h"
#include "util.h"
#include "version.h"

#define DEFAULT_EXTENSION ".pei"

static void usage(FILE *out)
{
    fputs("usage: proto-asm <chip.s> [-o <image>] [--lst <listing>]\n"
          "       proto-asm --core <sc0|sc1|sc2|sc3> <source.s> [-o <image>] [--lst <listing>]\n"
          "       proto-asm --dump <image>\n"
          "\n"
          "  --core    assemble a program for this sub-core; without it, the source\n"
          "            says what runs where with `.core` lines\n"
          "  -o        output file (default: the source name with " DEFAULT_EXTENSION "; - for standard output)\n"
          "  --lst     also write a listing: every state and setting with its encoding\n"
          "  --dump    print an Image file as text\n"
          "  --version\n"
          "  --help\n", out);
}

static int cannot(const char *what, const char *path)
{
    fprintf(stderr, "error: cannot %s `%s`: %s\n", what, path, strerror(errno));
    return 1;
}

static int dump(const char *path)
{
    size_t len;
    uint8_t *data = read_file(path, &len);
    if (!data)
        return cannot("read", path);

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
    return fflush(stdout) ? cannot("write", "standard output") : 0;
}

static bool same_file(const char *a, const char *b)
{
    struct stat sa, sb;

    return stat(a, &sa) == 0 && stat(b, &sb) == 0 && sa.st_dev == sb.st_dev && sa.st_ino == sb.st_ino;
}

static int write_output(const char *path, const uint8_t *data, size_t len)
{
    if (strcmp(path, "-") == 0) {
        bool ok = fwrite(data, 1, len, stdout) == len && fflush(stdout) == 0;
        return ok ? 0 : cannot("write", "standard output");
    }
    FILE *f = fopen(path, "wb");
    if (!f)
        return cannot("write", path);
    bool ok = fwrite(data, 1, len, f) == len;
    ok = fclose(f) == 0 && ok;
    return ok ? 0 : cannot("write", path);
}

// "dir/uart_tx.s" -> "uart_tx.pei"
static char *default_output(const char *source)
{
    const char *name = strrchr(source, '/') ? strrchr(source, '/') + 1 : source;
    const char *dot = strrchr(name, '.');
    StrBuf path = {0};

    str_add(&path, "%.*s" DEFAULT_EXTENSION, dot && dot != name ? (int)(dot - name) : (int)strlen(name), name);
    return path.text;
}

static bool is_source(const Program *source, const char *path)
{
    for (size_t i = 0; i < source->file_count; i++)
        if (same_file(source->files[i]->path, path))
            return true;
    return false;
}

static int write_results(const Chip *chip, const Diag *d, const char *output, const char *listing)
{
    Image img;
    ImageError err;
    uint8_t *data = NULL;
    size_t len;
    int status = 1;

    chip_write_image(chip, d, &img);
    if (image_encode(&img, &data, &len, &err))
        status = write_output(output, data, len);
    else
        fprintf(stderr, "error: `%s`: %s\n", output, err.text);
    free(data);
    image_free(&img);

    if (status == 0 && listing) {
        FILE *f = fopen(listing, "w");
        if (f)
            chip_write_listing(chip, f);
        if (!f || fclose(f) != 0)
            status = cannot("write", listing);
    }
    return status;
}

// `core` is a CORE_ number, or -1 for a whole chip.
static int assemble(const char *path, int core, const char *output, const char *listing)
{
    Diag d;
    Program source;
    int status = 1;

    diag_init(&d);
    if (!program_read(&source, path, core, &d)) {
        cannot("read", path);
    } else {
        Chip chip;
        chip_assemble(&chip, &source, &d);
        diag_end(&d);
        if (d.errors)
            fprintf(stderr, "`%s` was not assembled: %d error%s\n", path, d.errors, d.errors == 1 ? "" : "s");
        else if (is_source(&source, output) || (listing && is_source(&source, listing)))
            fprintf(stderr, "error: the output would overwrite a source file of `%s`\n", path);
        else
            status = write_results(&chip, &d, output, listing);
        chip_free(&chip);
    }
    program_free(&source);
    diag_free(&d);
    return status;
}

int main(int argc, char **argv)
{
    static const struct option options[] = {
        { "core",    required_argument, NULL, 'c' },
        { "lst",     required_argument, NULL, 'l' },
        { "dump",    required_argument, NULL, 'd' },
        { "version", no_argument,       NULL, 'v' },
        { "help",    no_argument,       NULL, 'h' },
        { 0 },
    };
    const char *core = NULL, *output = NULL, *listing = NULL;
    int opt;

    while ((opt = getopt_long(argc, argv, "o:h", options, NULL)) != -1) {
        switch (opt) {
        case 'c': core = optarg; break;
        case 'o': output = optarg; break;
        case 'l': listing = optarg; break;
        case 'd': return dump(optarg);
        case 'v': printf("proto-asm %s (%s)\n", PROTO_ASM_VERSION, PROTO_ASM_COMMIT); return 0;
        case 'h': usage(stdout); return 0;
        default:  usage(stderr); return 2;
        }
    }
    if (argc - optind != 1) {
        usage(stderr);
        return 2;
    }
    int number = -1;
    if (core) {
        number = CORE_SC0;
        while (number < CORE_COUNT && strcmp(core, CORE_NAMES[number]) != 0)
            number++;
    }
    if (number == CORE_COUNT) {
        fprintf(stderr, "error: `--core %s`: use sc0, sc1, sc2 or sc3%s\n", core,
                strcmp(core, CORE_NAMES[CORE_MAIN]) == 0 ? " (the main core is not supported yet)" : "");
        return 2;
    }

    char *path = output ? NULL : default_output(argv[optind]);
    int status = assemble(argv[optind], number, output ? output : path, listing);
    free(path);
    return status;
}

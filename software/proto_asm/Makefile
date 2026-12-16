# proto-asm: `make` builds build/proto-asm, `make test` builds and runs the tests.
# `make -B test ASAN=1` also checks memory accesses (needs the compiler's libasan).

CFLAGS ?= -O2 -g
ALL_CFLAGS = -std=c11 -D_GNU_SOURCE -Iinclude -Wall -Wextra -Wshadow $(CFLAGS)
SANITIZE = -fsanitize=undefined -fsanitize-undefined-trap-on-error $(if $(ASAN),-fsanitize=address)

LIB_SRC = src/crc32.c src/image.c src/dump.c
HEADERS = $(wildcard include/*.h)

all: build/proto-asm

build/proto-asm: src/main.c $(LIB_SRC) $(HEADERS) Makefile | build
	$(CC) $(ALL_CFLAGS) -o $@ src/main.c $(LIB_SRC)

build/test_image: tests/test_image.c $(LIB_SRC) $(HEADERS) Makefile | build
	$(CC) $(ALL_CFLAGS) $(SANITIZE) -o $@ tests/test_image.c $(LIB_SRC)

build:
	mkdir -p $@

test: build/proto-asm build/test_image
	build/test_image build/example.bin
	build/proto-asm --dump build/example.bin > build/example.txt

clean:
	rm -rf build

.PHONY: all test clean

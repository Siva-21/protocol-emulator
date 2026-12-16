# proto-asm: `make` builds build/proto-asm, `make test` builds and runs the tests.
# `make -B test ASAN=1` also checks memory accesses (needs the compiler's libasan).

COMMIT := $(shell git describe --always --dirty 2>/dev/null || echo unknown)
CFLAGS ?= -O2 -g
ALL_CFLAGS = -std=c11 -D_GNU_SOURCE -DPROTO_ASM_COMMIT='"$(COMMIT)"' -Iinclude -Wall -Wextra -Wshadow $(CFLAGS)
SANITIZE = -fsanitize=undefined -fsanitize-undefined-trap-on-error $(if $(ASAN),-fsanitize=address)

SRC = $(wildcard src/*.c)
HEADERS = $(wildcard include/*.h)
IMAGE_SRC = src/crc32.c src/image.c src/dump.c

all: build/proto-asm

build/proto-asm: $(SRC) $(HEADERS) Makefile | build
	$(CC) $(ALL_CFLAGS) -o $@ $(SRC)

# The same program with run-time checks, for the tests
build/proto-asm-checked: $(SRC) $(HEADERS) Makefile | build
	$(CC) $(ALL_CFLAGS) $(SANITIZE) -o $@ $(SRC)

build/test_image: tests/test_image.c $(IMAGE_SRC) $(HEADERS) Makefile | build
	$(CC) $(ALL_CFLAGS) $(SANITIZE) -o $@ tests/test_image.c $(IMAGE_SRC)

build:
	mkdir -p $@

test: build/proto-asm build/proto-asm-checked build/test_image
	build/test_image
	python3 tests/run.py build/proto-asm-checked

clean:
	rm -rf build

.PHONY: all test clean

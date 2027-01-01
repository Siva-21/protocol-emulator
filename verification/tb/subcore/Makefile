# tb/subcore: cocotb + Verilator, one build for every protocol. How to run: README.md.
#
#   make                                   every test (env + all protocols), RANDOM seed
#   make TEST=test_uart_tx                 tests whose name matches (regex)
#   make SEED=7                            reproduce a run
#   make PROGRAM=software/.../my_uart.s TEST=test_uart_tx    one program instead of the list
#   make WAVES=1                           dump.fst (run `make clean` first when switching)
#   make SVA=continue TEST=... SEED=...    do not stop at the first SVA failure (debug)
#   python3 scripts/run_seeds.py --seeds 20       many seeds in parallel + coverage
#
# Every `make` ends with a summary report in verification/reports/tb_subcore/
# (scripts/report.py), also when tests fail; the exit code is the tests' result.

REPO := $(abspath ../../..)

SIM ?= verilator
TOPLEVEL_LANG = verilog

# DUT (sc_pair + pin_layer + prescaler), wrapper, generic and protocol assertions
RTL = $(shell sed 's/\#.*//' $(REPO)/src/sc_pair/sc_pair.f $(REPO)/src/pin_layer/pin_layer.f | sort -u) \
      src/sys_ctrl/sys_ctrl_psc.sv
VERILOG_SOURCES = $(addprefix $(REPO)/,$(RTL)) \
                  $(CURDIR)/hdl/tb_subcore.sv $(CURDIR)/hdl/pads_sva.sv \
                  $(wildcard $(CURDIR)/protocols/*/*.sv)
COCOTB_TOPLEVEL = tb_subcore

# Test modules: env/test_env.py and every protocols/<p>/test_*.py
comma := ,
space := $(subst ,, )
TEST_MODULES = env.test_env $(basename $(notdir $(wildcard protocols/*/test_*.py)))
COCOTB_TEST_MODULES ?= $(subst $(space),$(comma),$(strip $(TEST_MODULES)))
export PYTHONPATH := $(CURDIR):$(subst $(space),:,$(abspath $(wildcard protocols/*))):$(PYTHONPATH)

# Knobs
ifdef TEST
export COCOTB_TEST_FILTER := $(TEST)
endif
ifdef SEED
export COCOTB_RANDOM_SEED := $(SEED)
endif
ifdef PROGRAM
export PROGRAM
endif
ifdef SVA
export SVA
endif
export PROTO_ASM := $(REPO)/software/proto_asm/build/proto-asm
export OUT_DIR ?= $(CURDIR)/sim_build/out

ifeq ($(SIM),verilator)
EXTRA_ARGS += --timing --assert
ifeq ($(WAVES),1)
EXTRA_ARGS += --trace --trace-fst --trace-structs
endif
endif

include $(shell cocotb-config --makefiles)/Makefile.sim

# `make` = cocotb's `sim`, then the report whatever the result
RUN_CMD = make$(if $(TEST), TEST='$(TEST)')$(if $(SEED), SEED=$(SEED))$(if $(PROGRAM), PROGRAM=$(PROGRAM))$(if $(SVA), SVA=$(SVA))
.DEFAULT_GOAL := run
run:
	@start=$$(date +%s); $(MAKE) --no-print-directory sim; status=$$?; \
	python3 scripts/report.py --results $(COCOTB_RESULTS_FILE) --command "$(RUN_CMD)" --started $$start; \
	exit $$status

# Before every run: build the assembler from software/ (its own Makefile; build/
# is git-ignored there) and drop the coverage files of the previous run.
# OUT_DIR keeps, per run: images/<program>_<core>.pei and .lst, cov_*.json.
$(COCOTB_RESULTS_FILE): prepare
prepare:
	$(MAKE) -s -C $(REPO)/software/proto_asm
	@mkdir -p $(OUT_DIR) && rm -f $(OUT_DIR)/cov_*.json

.PHONY: prepare run

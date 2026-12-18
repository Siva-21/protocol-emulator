# tb/subcore: cocotb + Verilator, one build for every protocol. How to run: README.md.
#
#   make                                   every test (env + all protocols), RANDOM seed
#   make TEST=test_uart_tx                 tests whose name matches (regex)
#   make SEED=7                            reproduce a run
#   make PROGRAM=software/.../my_uart.s TEST=test_uart_tx    one program instead of the list
#   make WAVES=1                           dump.fst (rebuild with -B when switching)
#   python3 scripts/run_seeds.py --seeds 20       many seeds in parallel + coverage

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
export PROTO_ASM := $(REPO)/software/proto_asm/build/proto-asm
export COV_DIR ?= $(CURDIR)/sim_build

ifeq ($(SIM),verilator)
EXTRA_ARGS += --timing --assert
ifeq ($(WAVES),1)
EXTRA_ARGS += --trace --trace-fst --trace-structs
endif
endif

include $(shell cocotb-config --makefiles)/Makefile.sim

# Before every run: build the assembler from software/ (its own Makefile; build/
# is git-ignored there) and drop the coverage files of the previous run.
$(COCOTB_RESULTS_FILE): prepare
prepare:
	$(MAKE) -s -C $(REPO)/software/proto_asm
	@mkdir -p $(COV_DIR) && rm -f $(COV_DIR)/cov_*.json

.PHONY: prepare

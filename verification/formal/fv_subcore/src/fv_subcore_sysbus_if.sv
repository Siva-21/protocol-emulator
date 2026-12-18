// fv_subcore_sysbus_if: sysbus interface properties of subcore. Only clk, rst_n
// and the bus target signals are used, so this file can also be used on the
// sysbus side. Counterpart (assume/assert swapped):
// ../../fv_sysbus/src/fv_sysbus_targets_if.sv (sc_* there).
// Testplan: ../testplan/subcore_fv_testplan.md
// Note: yosys-slang takes boolean properties only, so "a |-> b" is written
// "a -> b" and "a |=> b" is written "$past(a) -> b".

module fv_subcore_sysbus_if (
  input logic        clk,
  input logic        rst_n,
  input logic        req_i,
  input logic        dir_i,
  input logic [6:0]  addr_i,
  input logic [15:0] wdata_i,
  input logic        wready_o,
  input logic        rready_o,
  input logic [15:0] rdata_o
);

  // ---------------------------------------------------------------------------
  // req_i, dir_i, addr_i
  // ---------------------------------------------------------------------------

  // 3101: req_i is free. Mirrors 2401 of fv_sysbus (at most one target selected per
  // clock); not expressible here, as the other targets' selects are not ports. No code.

  // ---------------------------------------------------------------------------
  // wdata_i
  // ---------------------------------------------------------------------------

  // 3102-3111: programming rules on applied writes. They need the model state
  // (halted, SA / SB, timers, program), so they are coded in fv_subcore_e2e.sv.

  // ---------------------------------------------------------------------------
  // wready_o, rready_o (not connected anywhere: D-BUS-9, Integration spec §3.3)
  // ---------------------------------------------------------------------------

  // wready_o = 1 in every clock (Impl spec §3, BUS-06, D-SC-2)
  ast_3112_wready_tied_1: assert property(
    @(posedge clk) disable iff (!rst_n)
      wready_o
  );

  // rready_o = 1 in every clock (Impl spec §3, BUS-06, D-SC-2)
  ast_3113_rready_tied_1: assert property(
    @(posedge clk) disable iff (!rst_n)
      rready_o
  );

  // ---------------------------------------------------------------------------
  // rdata_o
  // ---------------------------------------------------------------------------

  // rdata_o = 0 while rst_n = 0 and in the first clock after reset release (Impl spec §4.0, §4.15, §7)
  ast_3114_rdata_zero_in_reset: assert property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> (rdata_o == 16'd0)
  );

  // 3115: read data in W+1 (mirrors 2403 of fv_sysbus) needs the expected data of
  // the model; coded in fv_subcore_e2e.sv.

  // ---------------------------------------------------------------------------
  // Covers
  // ---------------------------------------------------------------------------

  // A write (BUS-02)
  cov_3115_write: cover property(
    @(posedge clk) disable iff (!rst_n)
      req_i && dir_i
  );

  // A read
  cov_3115_read: cover property(
    @(posedge clk) disable iff (!rst_n)
      req_i && !dir_i
  );

endmodule

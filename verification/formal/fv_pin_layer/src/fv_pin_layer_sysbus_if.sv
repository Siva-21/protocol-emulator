// fv_pin_layer_sysbus_if: sysbus interface properties of pin_layer. Only clk,
// rst_n and the bus target signals are used, so this file can also be used on the
// sysbus side. Counterpart (assume/assert swapped):
// ../../fv_sysbus/src/fv_sysbus_targets_if.sv (pl_* there).
// Testplan: ../testplan/pin_layer_fv_testplan.md
// Note: yosys-slang takes boolean properties only, so "a |-> b" is written
// "a -> b" and "a |=> b" is written "$past(a) -> b".

module fv_pin_layer_sysbus_if (
  input logic        clk,
  input logic        rst_n,
  input logic        req_i,
  input logic        dir_i,
  input logic [4:0]  addr_i,
  input logic [15:0] wdata_i,
  input logic        wready_o,
  input logic        rready_o,
  input logic [15:0] rdata_o
);

  // ---------------------------------------------------------------------------
  // req_i, dir_i, addr_i, wdata_i
  // ---------------------------------------------------------------------------

  // req_i is free. Mirrors 2401 of fv_sysbus (at most one target selected per clock);
  // not expressible here, as the other targets' selects are not ports. No code.
  // dir_i, addr_i, wdata_i are free. No code.

  // ---------------------------------------------------------------------------
  // wready_o, rready_o (not connected anywhere: D-BUS-9, D-TOP-8)
  // ---------------------------------------------------------------------------

  // wready_o = 1 in every clock (Impl spec §3, BUS-06, D-PL-10)
  ast_4101_wready_tied_1: assert property(
    @(posedge clk)
      wready_o
  );

  // rready_o = 1 in every clock (Impl spec §3, BUS-06, D-PL-10)
  ast_4102_rready_tied_1: assert property(
    @(posedge clk)
      rready_o
  );

  // ---------------------------------------------------------------------------
  // rdata_o
  // ---------------------------------------------------------------------------

  // rdata_o = 0 while rst_n = 0 and in the first clock after reset release (Impl spec §4.0, §7)
  ast_4103_rdata_zero_in_reset: assert property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> (rdata_o == 16'd0)
  );

  // 4104: read data in W+1 (mirrors 2404 of fv_sysbus) needs the register shadows
  // and in_o; coded in fv_pin_layer_e2e.sv.

  // ---------------------------------------------------------------------------
  // Covers
  // ---------------------------------------------------------------------------

  // A write (BUS-02)
  cov_4104_write: cover property(
    @(posedge clk) disable iff (!rst_n)
      req_i && dir_i
  );

  // A read
  cov_4104_read: cover property(
    @(posedge clk) disable iff (!rst_n)
      req_i && !dir_i
  );

endmodule

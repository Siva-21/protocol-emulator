// fv_sys_ctrl_sysbus_if: sysbus interface properties of sys_ctrl (bus target port
// 0x1C00-0x1C0F: ready tied 1, read data in W+1). Only clk, rst_n and the bus
// target signals are used. Testplan: ../testplan/sys_ctrl_fv_testplan.md
// Note: yosys-slang takes boolean properties only, so "a |-> b" is written
// "a -> b" and "a |=> b" is written "$past(a) -> b".

module fv_sys_ctrl_sysbus_if (
  input logic        clk,
  input logic        rst_n,
  input logic        req_i,
  input logic        dir_i,
  input logic [15:0] addr_i,
  input logic [15:0] wdata_i,
  input logic        wready_o,
  input logic        rready_o,
  input logic [15:0] rdata_o
);

  // ---------------------------------------------------------------------------
  // req_i, dir_i, addr_i, wdata_i
  // ---------------------------------------------------------------------------

  // req_i, dir_i, addr_i, wdata_i: free inputs. 2401 of fv_sysbus (one-hot selects)
  // is not expressible here: req_i is one bit and the other selects are not ports.
  // AS-1 (req_i only with addr_i[15:4] = 0x1C0) is not assumed (5510).

  // ---------------------------------------------------------------------------
  // wready_o, rready_o
  // ---------------------------------------------------------------------------

  // wready_o = 1 in every clock (Impl spec §2.1, D-6, BUS-06, T0)
  ast_5101_wready_tied_1: assert property(
    @(posedge clk) disable iff (!rst_n)
      wready_o
  );

  // rready_o = 1 in every clock (Impl spec §2.1, D-6, BUS-06, T0)
  ast_5102_rready_tied_1: assert property(
    @(posedge clk) disable iff (!rst_n)
      rready_o
  );

  // ---------------------------------------------------------------------------
  // rdata_o
  // ---------------------------------------------------------------------------

  // 5103: read data in W+1 (mirrors 2402 of fv_sysbus) needs the expected data of
  // the other interfaces (mc_run_o, sc_halted_i, irq_o, wait_o): coded in
  // fv_sys_ctrl_e2e.sv. No reset row: rdata_o is don't-care outside W+1.

  // ---------------------------------------------------------------------------
  // Covers
  // ---------------------------------------------------------------------------

  // sys_ctrl is written (T6)
  cov_5101_write: cover property(
    @(posedge clk) disable iff (!rst_n)
      req_i && dir_i
  );

  // sys_ctrl is read (T6)
  cov_5102_read: cover property(
    @(posedge clk) disable iff (!rst_n)
      req_i && !dir_i
  );

  // A write and a read in consecutive clocks (T6)
  cov_5103_write_then_read: cover property(
    @(posedge clk) disable iff (!rst_n)
      $past(req_i && dir_i) && req_i && !dir_i
  );

endmodule

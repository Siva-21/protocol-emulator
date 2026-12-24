// fv_sys_ctrl_subcore_if: sub-core interface properties of sys_ctrl (RUN_MASK run
// and halt strobes, prescaler ticks, status inputs; bit n = SCn). Only clk, rst_n
// and the sub-core signals are used. Mirrors fv_subcore_sys_ctrl_if.sv (3201-3212)
// with the roles swapped: its assumptions are assertions here and vice versa.
// Testplan: ../testplan/sys_ctrl_fv_testplan.md
// Note: yosys-slang takes boolean properties only, so "a |-> b" is written
// "a -> b" and "a |=> b" is written "$past(a) -> b".

module fv_sys_ctrl_subcore_if (
  input logic       clk,
  input logic       rst_n,
  input logic [3:0] sc_run_o,
  input logic [3:0] sc_halt_o,
  input logic [2:0] tick_o,
  input logic [3:0] sc_fa_space_i,
  input logic [3:0] sc_fb_ne_i,
  input logic [3:0] sc_ntf_i,
  input logic [3:0] sc_halted_i,
  input logic [3:0] sc_err_i
);

  // ---------------------------------------------------------------------------
  // Helper logic
  // ---------------------------------------------------------------------------

  // Tick period counter (12 bits, as the prescaler): clocks since the last reset
  // release or the last clock with tick_o = 3'b111 (restart, Sys_ctrl spec §7.2);
  // fv_tick_ref = 1 in the first clock after reset release (count 0, no tick due)
  logic [11:0] fv_tick_c;
  logic        fv_tick_ref;
  always_ff @(posedge clk) begin
    fv_tick_ref <= !rst_n;
    if (!rst_n)                 fv_tick_c <= 12'd0;
    else if (tick_o == 3'b111)  fv_tick_c <= 12'd1;
    else                        fv_tick_c <= fv_tick_c + 12'd1;
  end

  // Expected ticks at the counter value (SYS-03: low 4, 8 or 12 bits all zero)
  logic fv_tick16_due, fv_tick256_due, fv_tick4096_due;
  assign fv_tick16_due   = fv_tick_c[3:0]  == 4'd0 && !fv_tick_ref;
  assign fv_tick256_due  = fv_tick_c[7:0]  == 8'd0 && !fv_tick_ref;
  assign fv_tick4096_due = fv_tick_c[11:0] == 12'd0 && !fv_tick_ref;

  // ---------------------------------------------------------------------------
  // sc_run_o
  // ---------------------------------------------------------------------------

  // sc_run_o[n] and sc_halt_o[n] are not both 1 in one clock, n = 0-3 (Impl spec
  // §2.2, §5.2 text, S-2). Mirrors 3201 of fv_subcore.
  ast_5301_run_halt_not_both: assert property(
    @(posedge clk)
      (sc_run_o & sc_halt_o) == 4'd0
  );

  // sc_run_o = 0 while rst_n = 0 and in the first clock after reset release
  // (Impl spec §3, §8, T1). Mirrors 3202 of fv_subcore.
  ast_5302_run_zero_in_reset: assert property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> (sc_run_o == 4'd0)
  );

  // ---------------------------------------------------------------------------
  // sc_halt_o
  // ---------------------------------------------------------------------------

  // sc_halt_o = 0 while rst_n = 0 and in the first clock after reset release
  // (Impl spec §3, §8, T1). Mirrors 3203 of fv_subcore.
  ast_5303_halt_zero_in_reset: assert property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> (sc_halt_o == 4'd0)
  );

  // ---------------------------------------------------------------------------
  // tick_o (3'b111 may occur in any clock: prescaler restart; closed by 5702)
  // ---------------------------------------------------------------------------

  // tick_o[0] = 1 exactly in the clocks 16*k (k >= 1) after the last reset release
  // or the last clock with tick_o = 3'b111 (16 = 2^4, the low 4 bits of the
  // 12-bit counter) (SYS-03, SB-04, Impl spec §5.1 text, §7.2, §8, T1, T2).
  // Mirrors 3204 of fv_subcore.
  ast_5304_tick16_period: assert property(
    @(posedge clk) disable iff (!rst_n)
      (tick_o != 3'b111) -> (tick_o[0] == fv_tick16_due)
  );

  // tick_o[1] = 1 exactly in the clocks 256*k (k >= 1) after the last reset release
  // or restart (256 = 2^8, the low 8 bits) (SYS-03, SB-04, Impl spec §5.1 text,
  // §7.2, T2). Mirrors 3205 of fv_subcore.
  ast_5305_tick256_period: assert property(
    @(posedge clk) disable iff (!rst_n)
      (tick_o != 3'b111) -> (tick_o[1] == fv_tick256_due)
  );

  // tick_o[2] = 1 exactly in the clocks 4096*k (k >= 1) after the last reset release
  // or restart (4096 = 2^12, all 12 bits) (SYS-03, SB-04, Impl spec §5.1 text,
  // §7.2, T2). Mirrors 3206 of fv_subcore.
  ast_5306_tick4096_period: assert property(
    @(posedge clk) disable iff (!rst_n)
      (tick_o != 3'b111) -> (tick_o[2] == fv_tick4096_due)
  );

  // tick_o = 0 while rst_n = 0 (Impl spec §3, §8). Mirrors 3207 of fv_subcore.
  ast_5307_tick_zero_in_reset: assert property(
    @(posedge clk)
      !rst_n -> (tick_o == 3'b000)
  );

  // ---------------------------------------------------------------------------
  // sc_fa_space_i, sc_fb_ne_i, sc_ntf_i, sc_halted_i, sc_err_i: reset values
  // (guaranteed by the Subcore spec; no assert here depends on them; removed in
  // the prove_no_sc task)
  // ---------------------------------------------------------------------------

  // sc_fa_space_i = 4'b1111 while rst_n = 0 and in the first clock after reset
  // release (Subcore spec §4.15, §4.14). Mirrors 3208 of fv_subcore.
  asm_5308_fa_space_reset: assume property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> (sc_fa_space_i == 4'b1111)
  );

  // sc_fb_ne_i = 0 while rst_n = 0 and in the first clock after reset release
  // (Subcore spec §4.15, §4.14). Mirrors 3209 of fv_subcore.
  asm_5309_fb_ne_reset: assume property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> (sc_fb_ne_i == 4'd0)
  );

  // sc_ntf_i = 0 while rst_n = 0 and in the first clock after reset release
  // (Subcore spec §4.15, §4.14). Mirrors 3210 of fv_subcore.
  asm_5310_ntf_reset: assume property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> (sc_ntf_i == 4'd0)
  );

  // sc_halted_i = 4'b1111 while rst_n = 0 and in the first clock after reset
  // release (SYS-01, Subcore spec §4.15, §7). Mirrors 3211 of fv_subcore.
  asm_5311_halted_reset: assume property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> (sc_halted_i == 4'b1111)
  );

  // sc_err_i = 0 while rst_n = 0 and in the first clock after reset release
  // (Subcore spec §4.15, §4.14, D-SC-13). Mirrors 3212 of fv_subcore.
  asm_5312_err_reset: assume property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> (sc_err_i == 4'd0)
  );

  // ---------------------------------------------------------------------------
  // Covers (bounded waits of 5304-5306 and the strobes)
  // ---------------------------------------------------------------------------

  // The first /16 tick after reset release, 16 clocks later (5304; step 17)
  cov_5304_first_tick16: cover property(
    @(posedge clk) disable iff (!rst_n)
      tick_o == 3'b001 && fv_tick_c == 12'd16
  );

  // A /16 tick 16 clocks after a prescaler restart (5304)
  cov_5304_tick16_after_restart: cover property(
    @(posedge clk) disable iff (!rst_n)
      tick_o == 3'b001 && fv_tick_c == 12'd16 && $past(tick_o, 16) == 3'b111
  );

  // A prescaler restart out of reset (5304-5306)
  cov_5304_restart: cover property(
    @(posedge clk) disable iff (!rst_n)
      !fv_tick_ref && tick_o == 3'b111
  );

  // The first /256 tick (5305; step 257, the deepest cover of the cover task)
  cov_5305_first_tick256: cover property(
    @(posedge clk) disable iff (!rst_n)
      tick_o == 3'b011
  );

  // The first /4096 tick without a restart (5306; step 4097, cover_long task only)
  cov_5306_first_tick4096: cover property(
    @(posedge clk) disable iff (!rst_n)
      tick_o == 3'b111 && fv_tick4096_due
  );

  // A RUN_MASK run strobe (5301)
  cov_5301_run_strobe: cover property(
    @(posedge clk) disable iff (!rst_n)
      sc_run_o != 4'd0
  );

  // A RUN_MASK halt strobe (5301)
  cov_5301_halt_strobe: cover property(
    @(posedge clk) disable iff (!rst_n)
      sc_halt_o != 4'd0
  );

  // Run strobes to all four sub-cores in one clock (SYS-02, SB-03, T2)
  cov_5301_run_all_same_clk: cover property(
    @(posedge clk) disable iff (!rst_n)
      sc_run_o == 4'b1111
  );

endmodule

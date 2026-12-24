// fv_subcore_sys_ctrl_if: sys_ctrl interface properties of subcore. Only clk,
// rst_n and the sys_ctrl signals are used, so this file can also be used on the
// sys_ctrl side. Testplan: ../testplan/subcore_fv_testplan.md
// Note: yosys-slang takes boolean properties only, so "a |-> b" is written
// "a -> b" and "a |=> b" is written "$past(a) -> b".

module fv_subcore_sys_ctrl_if (
  input logic       clk,
  input logic       rst_n,
  input logic       run_i,
  input logic       halt_i,
  input logic [2:0] tick_i,
  input logic       fa_space_o,
  input logic       fb_ne_o,
  input logic       ntf_o,
  input logic       halted_o,
  input logic       err_o
);

  // ---------------------------------------------------------------------------
  // Helper logic
  // ---------------------------------------------------------------------------

  // Tick period counter (12 bits, as the prescaler): clocks since the last reset
  // release or the last clock with tick_i = 3'b111 (restart, Sys_ctrl spec §7.2);
  // fv_tick_ref = 1 in the first clock after reset release (count 0, no tick due)
  logic [11:0] fv_tick_c;
  logic        fv_tick_ref;
  always_ff @(posedge clk) begin
    fv_tick_ref <= !rst_n;
    if (!rst_n)                 fv_tick_c <= 12'd0;
    else if (tick_i == 3'b111)  fv_tick_c <= 12'd1;
    else                        fv_tick_c <= fv_tick_c + 12'd1;
  end

  // Expected ticks at the counter value (SYS-03: low 4, 8 or 12 bits all zero)
  logic fv_tick16_due, fv_tick256_due, fv_tick4096_due;
  assign fv_tick16_due   = fv_tick_c[3:0]  == 4'd0 && !fv_tick_ref;
  assign fv_tick256_due  = fv_tick_c[7:0]  == 8'd0 && !fv_tick_ref;
  assign fv_tick4096_due = fv_tick_c[11:0] == 12'd0 && !fv_tick_ref;

  // ---------------------------------------------------------------------------
  // run_i
  // ---------------------------------------------------------------------------

  // run_i and halt_i are not both 1 in one clock (Sys_ctrl spec §2.2, §5.2: halt wins)
  asm_3201_run_halt_not_both: assume property(
    @(posedge clk)
      !(run_i && halt_i)
  );

  // run_i = 0 while rst_n = 0 and in the first clock after reset release (Sys_ctrl spec §3, §5.2, §8)
  asm_3202_run_zero_in_reset: assume property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> !run_i
  );

  // ---------------------------------------------------------------------------
  // halt_i
  // ---------------------------------------------------------------------------

  // halt_i = 0 while rst_n = 0 and in the first clock after reset release (Sys_ctrl spec §3, §5.2, §8)
  asm_3203_halt_zero_in_reset: assume property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> !halt_i
  );

  // ---------------------------------------------------------------------------
  // tick_i (3'b111 may occur in any clock: prescaler restart)
  // ---------------------------------------------------------------------------

  // tick_i[0] = 1 exactly in the clocks 16*k (k >= 1) after the last reset release
  // or the last clock with tick_i = 3'b111 (16 = 2^4, the low 4 bits of the
  // 12-bit counter) (SYS-03, Sys_ctrl spec §5.1, §7.2)
  asm_3204_tick16_period: assume property(
    @(posedge clk) disable iff (!rst_n)
      (tick_i != 3'b111) -> (tick_i[0] == fv_tick16_due)
  );

  // tick_i[1] = 1 exactly in the clocks 256*k (k >= 1) after the last reset release
  // or restart (256 = 2^8, the low 8 bits) (SYS-03, Sys_ctrl spec §5.1, §7.2)
  asm_3205_tick256_period: assume property(
    @(posedge clk) disable iff (!rst_n)
      (tick_i != 3'b111) -> (tick_i[1] == fv_tick256_due)
  );

  // tick_i[2] = 1 exactly in the clocks 4096*k (k >= 1) after the last reset release
  // or restart (4096 = 2^12, all 12 bits) (SYS-03, Sys_ctrl spec §5.1, §7.2)
  asm_3206_tick4096_period: assume property(
    @(posedge clk) disable iff (!rst_n)
      (tick_i != 3'b111) -> (tick_i[2] == fv_tick4096_due)
  );

  // tick_i = 0 while rst_n = 0 (Sys_ctrl spec §5.1, §8)
  asm_3207_tick_zero_in_reset: assume property(
    @(posedge clk)
      !rst_n -> (tick_i == 3'b000)
  );

  // ---------------------------------------------------------------------------
  // fa_space_o, fb_ne_o, ntf_o, halted_o, err_o: reset values
  // ---------------------------------------------------------------------------

  // fa_space_o = 1 while rst_n = 0 and in the first clock after reset release (Impl spec §4.15, §4.14)
  ast_3208_fa_space_reset: assert property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> fa_space_o
  );

  // fb_ne_o = 0 while rst_n = 0 and in the first clock after reset release (Impl spec §4.15, §4.14)
  ast_3209_fb_ne_reset: assert property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> !fb_ne_o
  );

  // ntf_o = 0 while rst_n = 0 and in the first clock after reset release (Impl spec §4.15, §4.14)
  ast_3210_ntf_reset: assert property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> !ntf_o
  );

  // halted_o = 1 while rst_n = 0 and in the first clock after reset release (G-02, Impl spec §4.15, §7)
  ast_3211_halted_reset: assert property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> halted_o
  );

  // err_o = 0 while rst_n = 0 and in the first clock after reset release (Impl spec §4.15, §4.14)
  ast_3212_err_reset: assert property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> !err_o
  );

  // ---------------------------------------------------------------------------
  // Covers (bounded waits of 3204-3206 and the strobes)
  // ---------------------------------------------------------------------------

  // The first /16 tick after reset release, 16 clocks later (3204)
  cov_3204_first_tick16: cover property(
    @(posedge clk) disable iff (!rst_n)
      tick_i == 3'b001 && fv_tick_c == 12'd16
  );

  // A /16 tick 16 clocks after a prescaler restart (3204)
  cov_3204_tick16_after_restart: cover property(
    @(posedge clk) disable iff (!rst_n)
      tick_i == 3'b001 && fv_tick_c == 12'd16 && $past(tick_i, 16) == 3'b111
  );

  // The first /256 tick (3205)
  cov_3205_first_tick256: cover property(
    @(posedge clk) disable iff (!rst_n)
      tick_i == 3'b011
  );

  // The first /4096 tick without a restart (3206)
  cov_3206_first_tick4096: cover property(
    @(posedge clk) disable iff (!rst_n)
      tick_i == 3'b111 && fv_tick4096_due
  );

  // A prescaler restart out of reset (3204-3206)
  cov_3204_restart: cover property(
    @(posedge clk) disable iff (!rst_n)
      !fv_tick_ref && tick_i == 3'b111
  );

  // A RUN_MASK run strobe and a halt strobe (3201)
  cov_3201_run_strobe: cover property(
    @(posedge clk) disable iff (!rst_n)
      run_i
  );

  // A RUN_MASK halt strobe
  cov_3201_halt_strobe: cover property(
    @(posedge clk) disable iff (!rst_n)
      halt_i
  );

endmodule

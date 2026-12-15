// fv_subcore_pin_layer_if: pin-layer interface properties of subcore. Only clk,
// rst_n and the pin-layer signals are used, so this file can also be used on the
// pin-layer side. Testplan: ../testplan/subcore_fv_testplan.md
// Note: yosys-slang takes boolean properties only, so "a |-> b" is written
// "a -> b" and "a |=> b" is written "$past(a) -> b".

module fv_subcore_pin_layer_if #(
  parameter IS_MASTER = 0
) (
  input logic        clk,
  input logic        rst_n,
  input logic [15:0] in_i,
  input logic [15:0] in_r_i,
  input logic [5:0]  q_o,
  input logic [5:0]  qoe_o,
  input logic [7:0]  tap_o,
  input logic        tap_oe_o
);

  // ---------------------------------------------------------------------------
  // Helper logic
  // ---------------------------------------------------------------------------

  // First-clock flag (in_r_i has no previous in_i in the first clock)
  logic fv_first_clk = 1'b1;
  always_ff @(posedge clk) fv_first_clk <= 1'b0;

  // ---------------------------------------------------------------------------
  // in_r_i
  // ---------------------------------------------------------------------------

  // in_r_i = in_i of the previous clock, from the second clock on, also during
  // reset (input chain has no reset, D-PL-1) (PL-12, Pin_layer spec §3, §4.3)
  asm_3301_in_r_is_in_delayed: assume property(
    @(posedge clk)
      !fv_first_clk -> (in_r_i == $past(in_i))
  );

  // ---------------------------------------------------------------------------
  // q_o, qoe_o
  // ---------------------------------------------------------------------------

  // 3302, 3303: q_o / qoe_o = 0 until the first SOFT_RESET need the bus write;
  // coded in fv_subcore_e2e.sv.

  // ---------------------------------------------------------------------------
  // tap_o, tap_oe_o
  // ---------------------------------------------------------------------------

  // (IS_MASTER = 0) tap_o = 0 in every clock (D-SC-14, Impl spec §3)
  ast_3304_partner_tap_zero: assert property(
    @(posedge clk)
      (IS_MASTER == 0) -> (tap_o == 8'd0)
  );

  // tap_o = 0 while rst_n = 0 and in the first clock after reset release (Impl spec §4.15, §7)
  ast_3305_tap_zero_in_reset: assert property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> (tap_o == 8'd0)
  );

  // (IS_MASTER = 0) tap_oe_o = 0 in every clock (D-SC-14, Impl spec §3)
  ast_3306_partner_tap_oe_zero: assert property(
    @(posedge clk)
      (IS_MASTER == 0) -> !tap_oe_o
  );

  // tap_oe_o = 0 while rst_n = 0 and in the first clock after reset release (Impl spec §4.15, §7)
  ast_3307_tap_oe_zero_in_reset: assert property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> !tap_oe_o
  );

  // (IS_MASTER = 1) tap_oe_o = qoe_o[5] in every clock (registered on the same edge)
  // (SC-OUT-05, Impl spec §3)
  ast_3912_tap_oe_is_qoe5: assert property(
    @(posedge clk)
      (IS_MASTER != 0) -> (tap_oe_o == qoe_o[5])
  );

  // ---------------------------------------------------------------------------
  // Covers
  // ---------------------------------------------------------------------------

  // A pin changes on in_i (seen one clock later on in_r_i) (3301)
  cov_3301_pin_change: cover property(
    @(posedge clk) disable iff (!rst_n)
      in_i != in_r_i
  );

  // (IS_MASTER = 1) taps show a non-zero lane group (3911)
  cov_3911_taps_nonzero: cover property(
    @(posedge clk) disable iff (!rst_n)
      IS_MASTER != 0 && tap_o != 8'd0
  );

endmodule

// fv_pin_layer_subcore_if: sub-core interface properties of pin_layer (output
// sources sc_q / sc_qoe / taps, and IN / IN_R to every sub-core). Only clk, rst_n
// and the sub-core signals are used, so this file can also be used on the sub-core
// side. Counterpart (assume/assert swapped):
// fv_subcore/src/fv_subcore_pin_layer_if.sv and fv_subcore_e2e.sv (q_o, qoe_o,
// tap_o, tap_oe_o, in_i, in_r_i there; branch verif/subcore).
// Testplan: ../testplan/pin_layer_fv_testplan.md
// Note: yosys-slang takes boolean properties only, so "a |-> b" is written
// "a -> b" and "a |=> b" is written "$past(a) -> b".

module fv_pin_layer_subcore_if (
  input logic        clk,
  input logic        rst_n,
  input logic [23:0] sc_q_i,
  input logic [23:0] sc_qoe_i,
  input logic [7:0]  tap0_i,
  input logic        tap0_oe_i,
  input logic [7:0]  tap2_i,
  input logic        tap2_oe_i,
  input logic [15:0] in_o,
  input logic [15:0] in_r_o
);

  // ---------------------------------------------------------------------------
  // Helper logic
  // ---------------------------------------------------------------------------

  // First-clock flag (in_r_o has no previous in_o in the first clock)
  logic fv_first_clk = 1'b1;
  always_ff @(posedge clk) fv_first_clk <= 1'b0;

  // Set once reset has been released (initialized, so a cover cannot be hit by the
  // arbitrary start values of the first clock)
  logic fv_rst_released = 1'b0;
  always_ff @(posedge clk) if (rst_n) fv_rst_released <= 1'b1;

  // ---------------------------------------------------------------------------
  // sc_q_i, sc_qoe_i
  // ---------------------------------------------------------------------------

  // sc_q_i = 0 while rst_n = 0 and in the first clock after reset release (Subcore
  // spec §4.15, D-SC-15, D-SC-21, Integration spec §4.3). Mirrors 3302 of fv_subcore, reduced:
  // the sub-core holds q at 0 until its first SOFT_RESET (srst_seen, Subcore spec v1.1),
  // a sub-core bus write that is not visible here, so only the reset part is kept.
  asm_4401_sc_q_zero_in_reset: assume property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> (sc_q_i == 24'd0)
  );

  // sc_qoe_i = 0 while rst_n = 0 and in the first clock after reset release (Subcore
  // spec §4.15, D-SC-15, D-SC-21, Integration spec §4.3). Mirrors 3303 of fv_subcore, reduced as 4401.
  asm_4402_sc_qoe_zero_in_reset: assume property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> (sc_qoe_i == 24'd0)
  );

  // ---------------------------------------------------------------------------
  // tap0_i, tap0_oe_i
  // ---------------------------------------------------------------------------

  // tap0_i = 0 while rst_n = 0 and in the first clock after reset release (Subcore spec
  // §4.15, §7). Mirrors 3305 of fv_subcore. 3304 (partner taps 0) is not mirrored: only
  // master taps reach the pin layer (D-TOP-7). Reduced as 4401: since Subcore spec v1.1 the
  // taps stay 0 until the first SOFT_RESET (D-SC-21), which is not visible here.
  asm_4403_tap0_zero_in_reset: assume property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> (tap0_i == 8'd0)
  );

  // tap0_oe_i = 0 while rst_n = 0 and in the first clock after reset release (Subcore
  // spec §4.15, §7). Mirrors 3307 of fv_subcore. 3306 (partner) is not mirrored (D-TOP-7).
  // Reduced as 4403 (tap_oe held at 0 until the first SOFT_RESET, D-SC-21).
  asm_4404_tap0_oe_zero_in_reset: assume property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> !tap0_oe_i
  );

  // tap0_oe_i = sc_qoe_i[5] (SC0 O5, bit 6*0 + 5) in every clock (registered on the same
  // edge) (SC-OUT-05, Subcore spec §3, §4.15, D-SC-22). Mirrors 3912 of fv_subcore.
  // Exact since Subcore spec v1.1 (KAN-33): SOFT_RESET sets tap_oe = qoe[5] = (OUT5.INIT
  // != Z). With v1.0 it was an over-constraint in the clock after a SOFT_RESET; the sby
  // task prove_no_oc showed that no assert depends on it (4702 uses tap0_oe_i itself).
  asm_4405_tap0_oe_is_qoe5: assume property(
    @(posedge clk)
      tap0_oe_i == sc_qoe_i[5]
  );

  // ---------------------------------------------------------------------------
  // tap2_i, tap2_oe_i
  // ---------------------------------------------------------------------------

  // tap2_i = 0 while rst_n = 0 and in the first clock after reset release (Subcore spec
  // §4.15, §7). Mirrors 3305 of fv_subcore.
  asm_4406_tap2_zero_in_reset: assume property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> (tap2_i == 8'd0)
  );

  // tap2_oe_i = 0 while rst_n = 0 and in the first clock after reset release (Subcore
  // spec §4.15, §7). Mirrors 3307 of fv_subcore.
  asm_4407_tap2_oe_zero_in_reset: assume property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> !tap2_oe_i
  );

  // tap2_oe_i = sc_qoe_i[17] (SC2 O5, bit 6*2 + 5) in every clock (registered on the
  // same edge) (SC-OUT-05, Subcore spec §3). Mirrors 3912 of fv_subcore.
  // Exact since Subcore spec v1.1 (D-SC-22, KAN-33), as 4405; with v1.0 an over-constraint
  // in the clock after a SOFT_RESET of SC2 (prove_no_oc: no assert depends on it).
  asm_4408_tap2_oe_is_qoe17: assume property(
    @(posedge clk)
      tap2_oe_i == sc_qoe_i[17]
  );

  // ---------------------------------------------------------------------------
  // in_r_o
  // ---------------------------------------------------------------------------

  // in_r_o = in_o of the previous clock, from the second clock on, also during
  // reset (input chain has no reset, D-PL-1) (PL-12, Impl spec §3, §6 T1).
  // Mirrors 3301 of fv_subcore.
  ast_4409_in_r_is_in_delayed: assert property(
    @(posedge clk)
      !fv_first_clk -> (in_r_o == $past(in_o))
  );

  // in_o: properties need the pads and the bus (48xx); coded in fv_pin_layer_e2e.sv.

  // ---------------------------------------------------------------------------
  // Covers
  // ---------------------------------------------------------------------------

  // An input changes on in_o (seen one clock later on in_r_o) (4409)
  cov_4409_in_change: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rst_released && in_o != in_r_o
  );

  // A sub-core output value is non-zero (pad sources 8-31, 4701)
  cov_4401_sc_q_nonzero: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rst_released && sc_q_i != 24'd0
  );

  // SC0 taps are non-zero (pad sources 32-39, 4701)
  cov_4403_tap0_nonzero: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rst_released && tap0_i != 8'd0
  );

  // SC2 taps are non-zero (pad sources 40-47, 4701)
  cov_4406_tap2_nonzero: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rst_released && tap2_i != 8'd0
  );

endmodule

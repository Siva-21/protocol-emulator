// fv_subcore_subcore_if: sub-core interface properties of subcore (SIG lines and
// pair crossing). Only clk, rst_n and these signals are used; the inputs mirror
// the outputs of the other IS_MASTER configuration (assume/assert swapped).
// Testplan: ../testplan/subcore_fv_testplan.md
// Note: yosys-slang takes boolean properties only, so "a |-> b" is written
// "a -> b" and "a |=> b" is written "$past(a) -> b".

module fv_subcore_subcore_if #(
  parameter IS_MASTER = 0
) (
  input logic        clk,
  input logic        rst_n,
  input logic [1:0]  sig_o,
  input logic [7:0]  sig_i,
  input logic [31:0] p_lo_i,
  input logic [31:0] p_hi_i,
  input logic [1:0]  split_o,
  input logic [2:0]  mstate_o,
  input logic        mheff_o,
  input logic [1:0]  m_split_i,
  input logic [2:0]  m_state_i,
  input logic        m_heff_i,
  input logic [31:0] lo_o,
  input logic [31:0] hi_o
);

  // ---------------------------------------------------------------------------
  // Helper logic
  // ---------------------------------------------------------------------------

  // Symbolic sub-core number n (0-3): bit 0 is fixed by the configuration (even
  // for a master, odd for a partner); bit 1 is any value chosen at the start and
  // then constant (no reset, holds itself; read_slang ignores (* anyconst *))
  logic fv_sc_n_hi;
  always_ff @(posedge clk) fv_sc_n_hi <= fv_sc_n_hi;

  logic [1:0] fv_sc_n;
  assign fv_sc_n = {fv_sc_n_hi, (IS_MASTER == 0) ? 1'b1 : 1'b0};

  // This sub-core's own SIG lines 2n+1:2n inside sig_i
  logic [1:0] fv_own_sig_in;
  assign fv_own_sig_in = sig_i[2*fv_sc_n +: 2];

  // ---------------------------------------------------------------------------
  // sig_i
  // ---------------------------------------------------------------------------

  // For one fixed sub-core number n (even when IS_MASTER = 1, odd when IS_MASTER = 0),
  // sig_i[2n+1:2n] = sig_o in every clock (SB-01, SC-STS-03, Integration spec §4 SIG)
  asm_3401_own_sig_lines: assume property(
    @(posedge clk)
      fv_own_sig_in == sig_o
  );

  // sig_i = 0 while rst_n = 0 and in the first clock after reset release. Mirrors 3403
  // (the other sub-cores) (Impl spec §4.15, Integration spec §4 SIG)
  asm_3402_sig_in_zero_in_reset: assume property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> (sig_i == 8'd0)
  );

  // ---------------------------------------------------------------------------
  // sig_o
  // ---------------------------------------------------------------------------

  // sig_o = 0 while rst_n = 0 and in the first clock after reset release (Impl spec §4.15, §7)
  ast_3403_sig_zero_in_reset: assert property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> (sig_o == 2'd0)
  );

  // ---------------------------------------------------------------------------
  // p_lo_i, p_hi_i (IS_MASTER = 1; unused on a partner)
  // ---------------------------------------------------------------------------

  // (IS_MASTER = 1) p_lo_i = 0 while rst_n = 0 and in the first clock after reset
  // release. Mirrors 3513 (IS_MASTER = 0) (Impl spec §4.15, §7)
  asm_3501_p_lo_zero_in_reset: assume property(
    @(posedge clk)
      (IS_MASTER != 0 && (!rst_n || !$past(rst_n))) -> (p_lo_i == 32'd0)
  );

  // (IS_MASTER = 1) p_hi_i = 0 while rst_n = 0 and in the first clock after reset
  // release. Mirrors 3514 (IS_MASTER = 0) (Impl spec §4.15, §7)
  asm_3502_p_hi_zero_in_reset: assume property(
    @(posedge clk)
      (IS_MASTER != 0 && (!rst_n || !$past(rst_n))) -> (p_hi_i == 32'd0)
  );

  // ---------------------------------------------------------------------------
  // split_o, mstate_o, mheff_o (IS_MASTER = 1; not connected on a partner)
  // ---------------------------------------------------------------------------

  // (IS_MASTER = 1) split_o = 0 while rst_n = 0 and in the first clock after reset release (SC-CFG-01,
  // Impl spec §4.15)
  ast_3503_split_zero_in_reset: assert property(
    @(posedge clk)
      (IS_MASTER != 0 && (!rst_n || !$past(rst_n))) -> (split_o == 2'd0)
  );

  // (IS_MASTER = 1) split_o changes only in a clock that follows a clock with
  // mheff_o = 1 (G-07, SC-WIN-01, O-11, Impl spec §3 port timing)
  ast_3504_split_changes_after_mheff: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER != 0 && split_o != $past(split_o)) -> $past(mheff_o)
  );

  // (IS_MASTER = 1) mstate_o = 0 while rst_n = 0 and in the first clock after reset release (Impl spec §4.15)
  ast_3505_mstate_zero_in_reset: assert property(
    @(posedge clk)
      (IS_MASTER != 0 && (!rst_n || !$past(rst_n))) -> (mstate_o == 3'd0)
  );

  // (IS_MASTER = 1) mheff_o = 1 while rst_n = 0 and in the first clock after reset release (Impl spec §4.15)
  ast_3506_mheff_one_in_reset: assert property(
    @(posedge clk)
      (IS_MASTER != 0 && (!rst_n || !$past(rst_n))) -> mheff_o
  );

  // 3507: mheff_o = halted_o needs halted_o (sys_ctrl); coded in fv_subcore_e2e.sv.

  // ---------------------------------------------------------------------------
  // m_split_i, m_state_i, m_heff_i (IS_MASTER = 0; unused on a master)
  // ---------------------------------------------------------------------------

  // (IS_MASTER = 0) m_split_i = 0 while rst_n = 0 and in the first clock after reset
  // release. Mirrors 3503 (IS_MASTER = 1) (SC-CFG-01, Impl spec §4.15)
  asm_3508_m_split_zero_in_reset: assume property(
    @(posedge clk)
      (IS_MASTER == 0 && (!rst_n || !$past(rst_n))) -> (m_split_i == 2'd0)
  );

  // (IS_MASTER = 0) m_split_i changes only in a clock that follows a clock with
  // m_heff_i = 1. Mirrors 3504 (IS_MASTER = 1) (G-07, SC-WIN-01, O-11)
  asm_3509_m_split_changes_after_m_heff: assume property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER == 0 && m_split_i != $past(m_split_i)) -> $past(m_heff_i)
  );

  // (IS_MASTER = 0) m_split_i != 3: SPLIT = 3 is not defined by any spec and is never
  // used. Mirrors 3111 (IS_MASTER = 1) (Architecture §4.11, SC-PRG-03)
  asm_3510_m_split_not_3: assume property(
    @(posedge clk)
      (IS_MASTER == 0) -> (m_split_i != 2'd3)
  );

  // (IS_MASTER = 0) m_state_i = 0 while rst_n = 0 and in the first clock after reset
  // release. Mirrors 3505 (IS_MASTER = 1) (Impl spec §4.15)
  asm_3511_m_state_zero_in_reset: assume property(
    @(posedge clk)
      (IS_MASTER == 0 && (!rst_n || !$past(rst_n))) -> (m_state_i == 3'd0)
  );

  // (IS_MASTER = 0) m_heff_i = 1 while rst_n = 0 and in the first clock after reset
  // release. Mirrors 3506 (IS_MASTER = 1) (Impl spec §4.15)
  asm_3512_m_heff_one_in_reset: assume property(
    @(posedge clk)
      (IS_MASTER == 0 && (!rst_n || !$past(rst_n))) -> m_heff_i
  );

  // ---------------------------------------------------------------------------
  // lo_o, hi_o (IS_MASTER = 0; not connected on a master)
  // ---------------------------------------------------------------------------

  // (IS_MASTER = 0) lo_o = 0 while rst_n = 0 and in the first clock after reset release (SC-CFG-01, Impl
  // spec §4.15)
  ast_3513_lo_zero_in_reset: assert property(
    @(posedge clk)
      (IS_MASTER == 0 && (!rst_n || !$past(rst_n))) -> (lo_o == 32'd0)
  );

  // (IS_MASTER = 0) hi_o = 0 while rst_n = 0 and in the first clock after reset release (SC-CFG-01, Impl
  // spec §4.15)
  ast_3514_hi_zero_in_reset: assert property(
    @(posedge clk)
      (IS_MASTER == 0 && (!rst_n || !$past(rst_n))) -> (hi_o == 32'd0)
  );

  // ---------------------------------------------------------------------------
  // Covers
  // ---------------------------------------------------------------------------

  // The own SIG line pulses (3401)
  cov_3401_own_sig_pulse: cover property(
    @(posedge clk) disable iff (!rst_n)
      sig_o != 2'd0
  );

  // Another sub-core's SIG line pulses (free lines of sig_i)
  cov_3401_other_sig_pulse: cover property(
    @(posedge clk) disable iff (!rst_n)
      (sig_i & ~(8'b11 << (2*fv_sc_n))) != 8'd0
  );

  // (IS_MASTER = 1) the split changes to 24/8 and to 32/0 (3504)
  cov_3504_split_24: cover property(
    @(posedge clk) disable iff (!rst_n)
      IS_MASTER != 0 && split_o == 2'd1
  );

  // (IS_MASTER = 1) the split is 32/0
  cov_3504_split_32: cover property(
    @(posedge clk) disable iff (!rst_n)
      IS_MASTER != 0 && split_o == 2'd2
  );

  // (IS_MASTER = 0) the master's split changes while the master is halted (3509)
  cov_3509_m_split_change: cover property(
    @(posedge clk) disable iff (!rst_n)
      IS_MASTER == 0 && m_split_i != $past(m_split_i)
  );

  // SIG pulse (3832)
  cov_3832_sig_pulse: cover property(
    @(posedge clk) disable iff (!rst_n)
      sig_o[1]
  );

  // (IS_MASTER = 0) the master reads a lent row through lo_o in 24/8 (3726)
  cov_3726_lent_row_read: cover property(
    @(posedge clk) disable iff (!rst_n)
      IS_MASTER == 0 && m_split_i == 2'd1 && lo_o != 32'd0
  );

endmodule

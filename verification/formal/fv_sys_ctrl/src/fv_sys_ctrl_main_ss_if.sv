// fv_sys_ctrl_main_ss_if: main_ss interface properties of sys_ctrl (main-core run
// flop, HALT / IRQ instruction inputs, WAIT vector). Only clk, rst_n and the main_ss
// signals are used. No main_ss formal testbench exists yet.
// Testplan: ../testplan/sys_ctrl_fv_testplan.md
// Note: yosys-slang takes boolean properties only, so "a |-> b" is written
// "a -> b" and "a |=> b" is written "$past(a) -> b".

module fv_sys_ctrl_main_ss_if (
  input logic        clk,
  input logic        rst_n,
  input logic        mc_run_o,
  input logic        mc_halt_i,
  input logic        mc_irq_i,
  input logic [15:0] wait_o,
  input logic        crc_idle_i,
  input logic        bs_valid_i
);

  // ---------------------------------------------------------------------------
  // Helper logic
  // ---------------------------------------------------------------------------

  // Set once reset has been released (initialized, so a cover cannot be hit by the
  // arbitrary start values of the first clock)
  logic fv_rst_released = 1'b0;
  always_ff @(posedge clk) if (rst_n) fv_rst_released <= 1'b1;

  // ---------------------------------------------------------------------------
  // mc_run_o
  // ---------------------------------------------------------------------------

  // mc_run_o = 0 while rst_n = 0 and in the first clock after reset release
  // (SYS-01, MC-05, Impl spec §3, §8, D-SYS-9)
  ast_5201_mc_run_zero_in_reset: assert property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> !mc_run_o
  );

  // ---------------------------------------------------------------------------
  // mc_halt_i, mc_irq_i, crc_idle_i, bs_valid_i
  // ---------------------------------------------------------------------------

  // Free inputs. The Impl spec §2.2 rule (mc_halt_i / mc_irq_i only in a clock where
  // the instruction executes, never while mc_run_o = 0) is not assumed.

  // ---------------------------------------------------------------------------
  // Covers
  // ---------------------------------------------------------------------------

  // The main core runs (5201)
  cov_5201_mc_running: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rst_released && mc_run_o
  );

endmodule

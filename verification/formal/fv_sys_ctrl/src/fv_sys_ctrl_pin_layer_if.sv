// fv_sys_ctrl_pin_layer_if: pin layer interface properties of sys_ctrl (host IRQ
// level, pad source 2). Only clk, rst_n and irq_o are used. Mirrors
// fv_pin_layer_sys_ctrl_if.sv (4501) with the roles swapped.
// Testplan: ../testplan/sys_ctrl_fv_testplan.md
// Note: yosys-slang takes boolean properties only, so "a |-> b" is written
// "a -> b" and "a |=> b" is written "$past(a) -> b".

module fv_sys_ctrl_pin_layer_if (
  input logic clk,
  input logic rst_n,
  input logic irq_o
);

  // ---------------------------------------------------------------------------
  // Helper logic
  // ---------------------------------------------------------------------------

  // Set once reset has been released (initialized, so a cover cannot be hit by the
  // arbitrary start values of the first clock)
  logic fv_rst_released = 1'b0;
  always_ff @(posedge clk) if (rst_n) fv_rst_released <= 1'b1;

  // ---------------------------------------------------------------------------
  // irq_o
  // ---------------------------------------------------------------------------

  // irq_o = 0 while rst_n = 0 and in the first clock after reset release (SYS-04,
  // Impl spec §3, §8, T1). Mirrors 4501 of fv_pin_layer.
  ast_5401_irq_low_in_reset: assert property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> !irq_o
  );

  // ---------------------------------------------------------------------------
  // Covers
  // ---------------------------------------------------------------------------

  // The IRQ level is high (pad source 2)
  cov_5401_irq_high: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rst_released && irq_o
  );

endmodule

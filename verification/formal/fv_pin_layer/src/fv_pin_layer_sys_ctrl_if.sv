// fv_pin_layer_sys_ctrl_if: sys_ctrl interface properties of pin_layer (host IRQ
// level, pad source 2). Only clk, rst_n and irq_i are used, so this file can also
// be used on the sys_ctrl side. No sys_ctrl formal testbench exists yet.
// Testplan: ../testplan/pin_layer_fv_testplan.md
// Note: yosys-slang takes boolean properties only, so "a |-> b" is written
// "a -> b" and "a |=> b" is written "$past(a) -> b".

module fv_pin_layer_sys_ctrl_if (
  input logic clk,
  input logic rst_n,
  input logic irq_i
);

  // ---------------------------------------------------------------------------
  // Helper logic
  // ---------------------------------------------------------------------------

  // Set once reset has been released (initialized, so a cover cannot be hit by the
  // arbitrary start values of the first clock)
  logic fv_rst_released = 1'b0;
  always_ff @(posedge clk) if (rst_n) fv_rst_released <= 1'b1;

  // ---------------------------------------------------------------------------
  // irq_i
  // ---------------------------------------------------------------------------

  // irq_i = 0 while rst_n = 0 and in the first clock after reset release (Sys_ctrl
  // spec §2, §3, §8: irq flop, reset 0; SYS-04)
  asm_4501_irq_low_in_reset: assume property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> !irq_i
  );

  // ---------------------------------------------------------------------------
  // Covers
  // ---------------------------------------------------------------------------

  // The IRQ level is high (pad source 2, 4701)
  cov_4501_irq_high: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rst_released && irq_i
  );

endmodule

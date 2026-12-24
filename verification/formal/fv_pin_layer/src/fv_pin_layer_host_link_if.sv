// fv_pin_layer_host_link_if: host_link interface properties of pin_layer (MISO,
// the loopback source of input 0). Only clk, rst_n and miso_i are used, so this
// file can also be used on the host_link side. Counterpart (assume/assert swapped):
// ../../fv_host_link/src/fv_host_link_host_if.sv (spi_miso_o there).
// Testplan: ../testplan/pin_layer_fv_testplan.md
// Note: yosys-slang takes boolean properties only, so "a |-> b" is written
// "a -> b" and "a |=> b" is written "$past(a) -> b".

module fv_pin_layer_host_link_if (
  input logic clk,
  input logic rst_n,
  input logic miso_i
);

  // ---------------------------------------------------------------------------
  // Helper logic
  // ---------------------------------------------------------------------------

  // Set once reset has been released (initialized, so a cover cannot be hit by the
  // arbitrary start values of the first clock)
  logic fv_rst_released = 1'b0;
  always_ff @(posedge clk) if (rst_n) fv_rst_released <= 1'b1;

  // ---------------------------------------------------------------------------
  // miso_i
  // ---------------------------------------------------------------------------

  // MISO is 0 in reset and in the first clock after reset release (Host_link spec §3,
  // D-HL-8, HL-07, HL-08, Integration spec §3.1). Mirrors 1108 of fv_host_link.
  // 1109-1111 need the SPI pins and are not expressible here.
  asm_4301_miso_low_in_reset: assume property(
    @(posedge clk)
      (!rst_n || !$past(rst_n)) -> !miso_i
  );

  // ---------------------------------------------------------------------------
  // Covers
  // ---------------------------------------------------------------------------

  // MISO is high (loopback source of input 0, 4804)
  cov_4301_miso_high: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rst_released && miso_i
  );

endmodule

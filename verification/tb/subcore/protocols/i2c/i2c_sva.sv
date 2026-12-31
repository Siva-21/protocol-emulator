// -----------------------------------------------------------------------------
// i2c_sva: the DUT's drive of the two I2C lines (protocols/i2c/i2c_testplan.md).
// Bound into tb_subcore; sees only the pin layer outputs uio_out / uio_oe.
// Off until cocotb sets `en`, `scl_bit` and `sda_bit` (uio index of each line).
//
//   I2C-1  open drain: the DUT only pulls a line low, never drives it high  (IC-C6)
//   I2C-2  the DUT never changes its SCL and its SDA drive in the same clock (IC-C6)
//
// A failure counts in `errors` and in its own n_<assertion>; only the first
// failure of each assertion in a test prints "SVA FAIL" (checked by env/tb.py).
// -----------------------------------------------------------------------------

`default_nettype none

module i2c_sva (
  input wire       clk,
  input wire       rst_n,
  input wire [7:0] uio_out,
  input wire [7:0] uio_oe
);

  // set from cocotb
  logic       en = 1'b0;
  logic [2:0] scl_bit = 3'd0, sda_bit = 3'd1;

  int errors = 0;                 // all failures, every assertion
  // failures per assertion (reset by cocotb at the start of each test);
  // only the first one of each is printed
  int n_i2c1_open_drain = 0;
  int n_i2c2_not_both = 0;

  wire scl_oe = uio_oe[scl_bit], sda_oe = uio_oe[sda_bit];
  logic scl_oe_q, sda_oe_q;
  logic [1:0] en_q;
  wire live = en && en_q[1];

  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      scl_oe_q <= 1'b0; sda_oe_q <= 1'b0; en_q <= 2'b00;
    end else begin
      scl_oe_q <= scl_oe; sda_oe_q <= sda_oe; en_q <= {en_q[0], en};
    end

  a_i2c1_open_drain: assert property (@(posedge clk) disable iff (!rst_n || !live)
      !(scl_oe && uio_out[scl_bit]) && !(sda_oe && uio_out[sda_bit]))
    else begin errors++; n_i2c1_open_drain++; if (n_i2c1_open_drain == 1) $display("SVA FAIL %t i2c_sva I2C-1 a line driven high", $time); end

  a_i2c2_not_both: assert property (@(posedge clk) disable iff (!rst_n || !live)
      !(scl_oe != scl_oe_q && sda_oe != sda_oe_q))
    else begin errors++; n_i2c2_not_both++; if (n_i2c2_not_both == 1) $display("SVA FAIL %t i2c_sva I2C-2 SCL and SDA drive changed in the same clock", $time); end

endmodule

bind tb_subcore i2c_sva u_i2c_sva (.clk(clk), .rst_n(rst_n), .uio_out(uio_out), .uio_oe(uio_oe));

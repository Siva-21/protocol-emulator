// -----------------------------------------------------------------------------
// swd_sva: SWCLK / SWDIO of the SWD host program (protocols/swd/swd_testplan.md).
// Bound into tb_subcore; sees the pads, the DUT's uio_oe and the TB's ext_uio_oe.
// Off until cocotb sets `en`, the pad indexes and `hi` (SWCLK high phase, clocks).
//
//   SWD-1  never the DUT and the target driving SWDIO in the same clock  (SW-C4)
//   SWD-2  the DUT changes its SWDIO drive (value or enable) only while SWCLK is low (SW-C3)
//   SWD-3  every SWCLK high phase lasts `hi` clocks                      (SW-C2)
//
// A failure counts in `errors` and in its own n_<assertion>; only the first
// failure of each assertion in a test prints "SVA FAIL" (checked by env/tb.py).
// -----------------------------------------------------------------------------

`default_nettype none

module swd_sva (
  input wire        clk,
  input wire        rst_n,
  input wire [23:0] pads,
  input wire [7:0]  uio_out,
  input wire [7:0]  uio_oe,
  input wire [7:0]  ext_uio_oe
);

  // set from cocotb
  logic        en = 1'b0;
  logic [4:0]  clk_sel = 5'd0;
  logic [2:0]  dio_bit = 3'd0;            // uio index of SWDIO
  logic [15:0] hi = 16'd1;

  int errors = 0;                 // all failures, every assertion
  // failures per assertion (reset by cocotb at the start of each test);
  // only the first one of each is printed
  int n_swd1_one_driver = 0;
  int n_swd2_change_while_low = 0;
  int n_swd3_high = 0;

  wire swclk = pads[clk_sel];
  wire host_oe = uio_oe[dio_bit], host_v = uio_out[dio_bit], tgt_oe = ext_uio_oe[dio_bit];
  logic swclk_q, host_oe_q, host_v_q;
  logic [15:0] ph;
  logic [1:0] en_q;
  wire live = en && en_q[1];

  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      swclk_q <= 1'b0; host_oe_q <= 1'b0; host_v_q <= 1'b0; ph <= 16'd0; en_q <= 2'b00;
    end else begin
      swclk_q <= swclk; host_oe_q <= host_oe; host_v_q <= host_v; en_q <= {en_q[0], en};
      ph <= (swclk != swclk_q) ? 16'd1 : (ph == 16'hFFFF ? ph : ph + 16'd1);
    end

  a_swd1_one_driver: assert property (@(posedge clk) disable iff (!rst_n || !live)
      !(host_oe && tgt_oe))
    else begin errors++; n_swd1_one_driver++; if (n_swd1_one_driver == 1) $display("SVA FAIL %t swd_sva SWD-1 host and target both drive SWDIO", $time); end

  a_swd2_change_while_low: assert property (@(posedge clk) disable iff (!rst_n || !live)
      (host_oe != host_oe_q || (host_oe && host_v != host_v_q)) |-> !swclk)
    else begin errors++; n_swd2_change_while_low++; if (n_swd2_change_while_low == 1) $display("SVA FAIL %t swd_sva SWD-2 host SWDIO changed while SWCLK high", $time); end

  a_swd3_high: assert property (@(posedge clk) disable iff (!rst_n || !live)
      !swclk && swclk_q |-> ph == hi)
    else begin errors++; n_swd3_high++; if (n_swd3_high == 1) $display("SVA FAIL %t swd_sva SWD-3 SWCLK high for %0d clocks, expected %0d", $time, ph, hi); end

endmodule

bind tb_subcore swd_sva u_swd_sva (.clk(clk), .rst_n(rst_n), .pads(pads), .uio_out(uio_out), .uio_oe(uio_oe),
                                   .ext_uio_oe(ext_uio_oe));

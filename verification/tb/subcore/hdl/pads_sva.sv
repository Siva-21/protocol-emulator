// -----------------------------------------------------------------------------
// pads_sva: assertions on the pads that hold for every protocol program.
// Bound into tb_subcore. Sees only pads (DUT outputs and the external drivers).
//
//   PAD-1  no contention on uio: the DUT and an external device both drive a
//          pad with different values (always on after reset)
//   PAD-2  while `en`: every output pad in `quiet` (set from cocotb, from the program's
//          `pins` metadata) stays released: uo = 0, uio_oe = 0. Pad index p as
//          in the pin layer: 0-6 = uo1-uo7, 7-14 = uio0-uio7.
//
// A failure counts in `errors` and in its own n_<assertion>; only the first
// failure of each assertion in a test prints "SVA FAIL"; cocotb checks `errors`
// at the end of every test (env/tb.py), so a failure fails the test.
// -----------------------------------------------------------------------------

`default_nettype none

module pads_sva (
  input wire       clk,
  input wire       rst_n,
  input wire [7:0] uo_out,
  input wire [7:0] uio_out,
  input wire [7:0] uio_oe,
  input wire [7:0] ext_uio_oe,
  input wire [7:0] ext_uio_out
);

  // set from cocotb
  logic        en       = 1'b0;
  logic [14:0] quiet    = 15'd0;

  int errors = 0;                 // all failures, every assertion
  // failures per assertion (reset by cocotb at the start of each test);
  // only the first one of each is printed
  int n_pad1_no_contention = 0;
  int n_pad2_quiet = 0;

  wire [7:0]  contention = uio_oe & ext_uio_oe & (uio_out ^ ext_uio_out);
  wire [14:0] driven     = {uio_oe, uo_out[7:1]};

  a_pad1_no_contention: assert property (@(posedge clk) disable iff (!rst_n)
      contention == 8'd0)
    else begin errors++; n_pad1_no_contention++; if (n_pad1_no_contention == 1) $display("SVA FAIL %t pads_sva PAD-1 contention on uio %b", $time, contention); end

  a_pad2_quiet: assert property (@(posedge clk) disable iff (!rst_n || !en)
      (driven & quiet) == 15'd0)
    else begin errors++; n_pad2_quiet++; if (n_pad2_quiet == 1) $display("SVA FAIL %t pads_sva PAD-2 unused pad driven %b", $time, driven & quiet); end

endmodule

bind tb_subcore pads_sva u_pads_sva (.*);

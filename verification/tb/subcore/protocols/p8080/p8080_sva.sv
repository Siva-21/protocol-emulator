// -----------------------------------------------------------------------------
// p8080_sva: pad rules of the 8080 write program (protocols/p8080/p8080_testplan.md).
// Bound into tb_subcore; sees only the pads. Off until cocotb sets `en` and the
// pad indexes of WR_n, D/C_n, CS_n and the first data pad (8 in a row).
//
//   P80-2  CS_n changes only while WR_n is high                     (PC-C3)
//
// D[7:0] and D/C_n may change at the WR_n fall (the device latches on the rise);
// their setup / hold around the rise is checked in test_p8080.py (PC-C4).
//
// A failure counts in `errors` and in its own n_<assertion>; only the first
// failure of each assertion in a test prints "SVA FAIL" (checked by env/tb.py).
// -----------------------------------------------------------------------------

`default_nettype none

module p8080_sva (
  input wire        clk,
  input wire        rst_n,
  input wire [23:0] pads
);

  // set from cocotb
  logic       en = 1'b0;
  logic [4:0] wr_sel = 5'd0, dc_sel = 5'd0, cs_sel = 5'd0, d0_sel = 5'd16;

  int errors = 0;                 // all failures, every assertion
  // failures per assertion (reset by cocotb at the start of each test);
  // only the first one of each is printed
  int n_p802_cs_while_wr_high = 0;

  wire       wr = pads[wr_sel], dc = pads[dc_sel], cs = pads[cs_sel];
  wire [7:0] d  = pads[d0_sel +: 8];
  logic [7:0] d_q;
  logic dc_q, cs_q;
  logic [1:0] en_q;
  wire live = en && en_q[1];

  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      d_q <= 8'd0; dc_q <= 1'b1; cs_q <= 1'b1; en_q <= 2'b00;
    end else begin
      d_q <= d; dc_q <= dc; cs_q <= cs; en_q <= {en_q[0], en};
    end

  a_p802_cs_while_wr_high: assert property (@(posedge clk) disable iff (!rst_n || !live)
      cs != cs_q |-> wr)
    else begin errors++; n_p802_cs_while_wr_high++; if (n_p802_cs_while_wr_high == 1) $display("SVA FAIL %t p8080_sva P80-2 CS_n changed while WR_n low", $time); end

endmodule

bind tb_subcore p8080_sva u_p8080_sva (.clk(clk), .rst_n(rst_n), .pads(pads));

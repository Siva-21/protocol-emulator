// -----------------------------------------------------------------------------
// jtag_sva: pad timing of the JTAG host program (protocols/jtag/jtag_testplan.md).
// Bound into tb_subcore; sees only the pads. Off until cocotb sets `en`, the pad
// indexes (of tb_subcore.pads) and `hi` / `lo` (TCK phases in clocks).
//
//   JTAG-1  TMS and TDI change only while TCK is low                    (JT-C3)
//   JTAG-2  every TCK high phase lasts `hi` clocks                      (JT-C2)
//   JTAG-3  every TCK low phase between two rises lasts at least `lo`   (JT-C2)
//
// A failure counts in `errors` and in its own n_<assertion>; only the first
// failure of each assertion in a test prints "SVA FAIL" (checked by env/tb.py).
// -----------------------------------------------------------------------------

`default_nettype none

module jtag_sva (
  input wire        clk,
  input wire        rst_n,
  input wire [23:0] pads
);

  // set from cocotb
  logic        en = 1'b0;
  logic [4:0]  tck_sel = 5'd0, tms_sel = 5'd0, tdi_sel = 5'd0;
  logic [15:0] hi = 16'd1, lo = 16'd1;

  int errors = 0;                 // all failures, every assertion
  // failures per assertion (reset by cocotb at the start of each test);
  // only the first one of each is printed
  int n_jtag1_data_while_tck_low = 0;
  int n_jtag2_high = 0;
  int n_jtag3_low = 0;

  wire tck = pads[tck_sel], tms = pads[tms_sel], tdi = pads[tdi_sel];
  logic tck_q, tms_q, tdi_q, seen;
  logic [15:0] ph;
  logic [1:0] en_q;
  wire live = en && en_q[1];

  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      tck_q <= 1'b0; tms_q <= 1'b1; tdi_q <= 1'b0; ph <= 16'd0; en_q <= 2'b00; seen <= 1'b0;
    end else begin
      tck_q <= tck; tms_q <= tms; tdi_q <= tdi; en_q <= {en_q[0], en};
      ph    <= (tck != tck_q) ? 16'd1 : (ph == 16'hFFFF ? ph : ph + 16'd1);
      seen  <= live && (seen || (tck && !tck_q));
    end

  a_jtag1_data_while_tck_low: assert property (@(posedge clk) disable iff (!rst_n || !live)
      (tms != tms_q || tdi != tdi_q) |-> !tck)
    else begin errors++; n_jtag1_data_while_tck_low++; if (n_jtag1_data_while_tck_low == 1) $display("SVA FAIL %t jtag_sva JTAG-1 TMS / TDI changed while TCK high", $time); end

  a_jtag2_high: assert property (@(posedge clk) disable iff (!rst_n || !live)
      !tck && tck_q |-> ph == hi)
    else begin errors++; n_jtag2_high++; if (n_jtag2_high == 1) $display("SVA FAIL %t jtag_sva JTAG-2 TCK high for %0d clocks, expected %0d", $time, ph, hi); end

  a_jtag3_low: assert property (@(posedge clk) disable iff (!rst_n || !live)
      tck && !tck_q && seen |-> ph >= lo)
    else begin errors++; n_jtag3_low++; if (n_jtag3_low == 1) $display("SVA FAIL %t jtag_sva JTAG-3 TCK low for %0d clocks, at least %0d expected", $time, ph, lo); end

endmodule

bind tb_subcore jtag_sva u_jtag_sva (.clk(clk), .rst_n(rst_n), .pads(pads));

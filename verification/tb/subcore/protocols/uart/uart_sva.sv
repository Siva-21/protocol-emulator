// -----------------------------------------------------------------------------
// uart_tx_sva: bit timing of a UART TX pad (protocols/uart/uart_testplan.md UT-C1 to
// UT-C3). Bound into tb_subcore; sees only the pads. Off until cocotb sets
// `en`, `sel` (pad index of tb_subcore.pads), `per` (bit period in clocks,
// whole number: FRAC = 0) and `nbits` (frame length, start bit included).
//
// A frame starts at a falling edge seen while idle (or right at the end of the
// previous frame); bit boundaries are every `per` clocks from that edge.
//
//   TX-1  inside a frame the line changes only at a bit boundary       (UT-C2, UT-C3)
//   TX-2  while idle, and at the end of the stop bit(s), the line is 1
//         unless that very clock is a new start edge                   (UT-C1)
//
// A failure counts in `errors` and in its own n_<assertion>; only the first
// failure of each assertion in a test prints "SVA FAIL" (checked by env/tb.py).
// -----------------------------------------------------------------------------

`default_nettype none

module uart_tx_sva (
  input wire        clk,
  input wire        rst_n,
  input wire [23:0] pads
);

  // set from cocotb
  logic        en    = 1'b0;
  logic [4:0]  sel   = 5'd0;
  logic [31:0] per   = 32'd1;
  logic [4:0]  nbits = 5'd10;

  int errors = 0;                 // all failures, every assertion
  // failures per assertion (reset by cocotb at the start of each test);
  // only the first one of each is printed
  int n_tx1_change_on_boundary = 0;
  int n_tx2_idle_high = 0;

  wire        line = pads[sel];
  logic       line_q, active;
  logic [31:0] ph;                       // clocks of the current bit before this one
  logic [4:0] bi;                        // bit index in the frame

  wire chg      = line != line_q;
  wire boundary = active && ph == per - 1;
  wire last     = boundary && bi == nbits - 1;

  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      line_q <= 1'b1;
      active <= 1'b0;
      ph     <= 32'd0;
      bi     <= 5'd0;
    end else begin
      line_q <= line;
      if (!en) begin
        active <= 1'b0;
      end else if (!active || last) begin
        active <= chg && !line;          // start edge
        ph     <= 32'd0;
        bi     <= 5'd0;
      end else if (boundary) begin
        ph     <= 32'd0;
        bi     <= bi + 5'd1;
      end else begin
        ph     <= ph + 32'd1;
      end
    end

  a_tx1_change_on_boundary: assert property (@(posedge clk) disable iff (!rst_n || !en)
      active && !boundary |-> !chg)
    else begin errors++; n_tx1_change_on_boundary++; if (n_tx1_change_on_boundary == 1) $display("SVA FAIL %t uart_tx_sva TX-1 line changed inside bit %0d (clock %0d of %0d)", $time, bi, ph + 1, per); end

  a_tx2_idle_high: assert property (@(posedge clk) disable iff (!rst_n || !en)
      (!active || last) && !line |-> chg)
    else begin errors++; n_tx2_idle_high++; if (n_tx2_idle_high == 1) $display("SVA FAIL %t uart_tx_sva TX-2 line low while idle / after the stop bit", $time); end

endmodule

bind tb_subcore uart_tx_sva u_uart_tx_sva (.clk(clk), .rst_n(rst_n), .pads(pads));

// -----------------------------------------------------------------------------
// spi_sva: pad timing of an SPI program, mode 0 (protocols/spi/spi_testplan.md).
// Bound into tb_subcore; sees only the pads and uio_oe. Off until cocotb sets
// `en`, the pad indexes (of tb_subcore.pads) and, per role, the timing.
//
//   role 0, the sub-core is the controller (it drives CS_n, SCK, MOSI):
//     SPI-1  MOSI changes only while SCK is low                          (SC-C3)
//     SPI-2  SCK is low while CS_n is high; CS_n changes only while SCK is low (SC-C1)
//     SPI-3  every SCK high phase lasts `hi` clocks; every low phase between
//            two bits of one byte lasts `lo` clocks                       (SC-C2)
//   role 1, the sub-core is the target (it drives MISO):
//     SPI-1  MISO changes only while SCK is low, while selected (CS_n low) (ST-C3)
//     SPI-4  MISO is released once CS_n has been high for more than `rel`
//            clocks, and driven once CS_n has been low for more than `drv` (ST-C1)
//
// A failure counts in `errors` and in its own n_<assertion>; only the first
// failure of each assertion in a test prints "SVA FAIL" (checked by env/tb.py).
// -----------------------------------------------------------------------------

`default_nettype none

module spi_sva (
  input wire        clk,
  input wire        rst_n,
  input wire [23:0] pads,
  input wire [7:0]  uio_oe
);

  // set from cocotb
  logic        en     = 1'b0;
  logic        role   = 1'b0;      // 0 controller, 1 target
  logic [4:0]  cs_sel = 5'd0, sck_sel = 5'd0, dout_sel = 5'd0;
  logic [2:0]  oe_bit = 3'd0;      // uio index of MISO (role 1)
  logic [15:0] hi = 16'd1, lo = 16'd1;
  logic [15:0] rel = 16'd5, drv = 16'd6;

  int errors = 0;                 // all failures, every assertion
  // failures per assertion (reset by cocotb at the start of each test);
  // only the first one of each is printed
  int n_spi1_data_while_sck_low = 0;
  int n_spi2_sck_idle = 0;
  int n_spi3_high = 0;
  int n_spi3_low = 0;
  int n_spi4_release = 0;
  int n_spi4_drive = 0;

  wire cs = pads[cs_sel], sck = pads[sck_sel], dout = pads[dout_sel];
  wire oe = uio_oe[oe_bit];
  logic cs_q, sck_q, dout_q;
  logic [15:0] ph;                 // clocks since the last SCK edge
  logic [15:0] cs_age;             // clocks since the last CS_n edge
  logic [2:0]  bitn;               // SCK rises so far in this byte (mod 8)
  logic [1:0]  en_q;               // checks start 2 clocks after `en` (pads selected)
  wire         live = en && en_q[1];

  wire sck_rise = sck && !sck_q, sck_fall = !sck && sck_q;

  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      cs_q <= 1'b1; sck_q <= 1'b0; dout_q <= 1'b0; en_q <= 2'b00;
      ph <= 16'd0; cs_age <= 16'd0; bitn <= 3'd0;
    end else begin
      cs_q <= cs; sck_q <= sck; dout_q <= dout; en_q <= {en_q[0], en};
      ph     <= (sck != sck_q) ? 16'd1 : (ph == 16'hFFFF ? ph : ph + 16'd1);
      cs_age <= (cs != cs_q) ? 16'd1 : (cs_age == 16'hFFFF ? cs_age : cs_age + 16'd1);
      if (cs) bitn <= 3'd0;
      else if (sck_rise) bitn <= bitn + 3'd1;
    end

  a_spi1_data_while_sck_low: assert property (@(posedge clk) disable iff (!rst_n || !live)
      dout != dout_q && !(role && (cs || cs_q)) |-> !sck)
    else begin errors++; n_spi1_data_while_sck_low++; if (n_spi1_data_while_sck_low == 1) $display("SVA FAIL %t spi_sva SPI-1 data line changed while SCK high", $time); end

  a_spi2_sck_idle: assert property (@(posedge clk) disable iff (!rst_n || !live || role)
      !((cs || cs != cs_q) && sck))
    else begin errors++; n_spi2_sck_idle++; if (n_spi2_sck_idle == 1) $display("SVA FAIL %t spi_sva SPI-2 SCK high while CS_n high, or CS_n changed with SCK high", $time); end

  a_spi3_high: assert property (@(posedge clk) disable iff (!rst_n || !live || role)
      sck_fall |-> ph == hi)
    else begin errors++; n_spi3_high++; if (n_spi3_high == 1) $display("SVA FAIL %t spi_sva SPI-3 SCK high for %0d clocks, expected %0d", $time, ph, hi); end

  a_spi3_low: assert property (@(posedge clk) disable iff (!rst_n || !live || role)
      sck_rise && bitn != 3'd0 |-> ph == lo)
    else begin errors++; n_spi3_low++; if (n_spi3_low == 1) $display("SVA FAIL %t spi_sva SPI-3 SCK low for %0d clocks inside a byte, expected %0d", $time, ph, lo); end

  a_spi4_release: assert property (@(posedge clk) disable iff (!rst_n || !live || !role)
      cs && cs_q && cs_age > rel |-> !oe)
    else begin errors++; n_spi4_release++; if (n_spi4_release == 1) $display("SVA FAIL %t spi_sva SPI-4 MISO driven %0d clocks after CS_n high", $time, cs_age); end

  a_spi4_drive: assert property (@(posedge clk) disable iff (!rst_n || !live || !role)
      !cs && !cs_q && cs_age > drv |-> oe)
    else begin errors++; n_spi4_drive++; if (n_spi4_drive == 1) $display("SVA FAIL %t spi_sva SPI-4 MISO not driven %0d clocks after CS_n low", $time, cs_age); end

endmodule

bind tb_subcore spi_sva u_spi_sva (.clk(clk), .rst_n(rst_n), .pads(pads), .uio_oe(uio_oe));

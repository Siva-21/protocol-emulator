// -----------------------------------------------------------------------------
// tb_subcore
//
// Top level of the sub-core protocol testbench (tb/subcore/README.md).
// DUT: sc_pair (SC0 master + SC1 partner), pin_layer, sys_ctrl_psc, wired as in
// tt_um_protocol_emulator. Everything else of the chip is replaced by cocotb.
//
//   bus_*      one bus master (cocotb). Absolute word addresses:
//                0x1000-0x107F SC0 window, 0x1080-0x10FF SC1 window,
//                0x1800-0x181F pin layer. Other addresses reach no target
//                (cocotb refuses them before driving).
//              An access is accepted at the clock edge where bus_req = 1;
//              read data is on bus_rdata after that edge (xr_q of the target).
//   ui_in      input pads, driven by cocotb (external devices)
//   ext_uio_*  external drivers on uio: wired-AND with the DUT, pull-up when no
//              one drives. uio = resolved level, fed back to the DUT's uio_in.
//   pads       every pad level: [7:0] ui, [15:8] uo (uo0 = 0, host link
//              not in this DUT), [23:16] uio (resolved)
//   probe0-3   pads[probe_selN]: single-bit copies that cocotb can wait on
//              with RisingEdge / FallingEdge
//
// Assertions are bound to this module from hdl/pads_sva.sv and from each
// protocols/<p>/<p>_sva.sv; they see only pads and bus read data.
// -----------------------------------------------------------------------------

`default_nettype none
`timescale 1ns / 1ps

module tb_subcore (
  input  wire        clk,
  input  wire        rst_n,
  // bus master
  input  wire        bus_req,
  input  wire        bus_we,
  input  wire [15:0] bus_addr,
  input  wire [15:0] bus_wdata,
  output wire [15:0] bus_rdata,
  // sys_ctrl RUN_MASK strobes (same-clock start / halt of SC0, SC1)
  input  wire [1:0]  run_i,
  input  wire [1:0]  halt_i,
  // pads
  input  wire [7:0]  ui_in,
  input  wire [7:0]  ext_uio_oe,
  input  wire [7:0]  ext_uio_out,
  output wire [7:0]  uo_out,
  output wire [7:0]  uio_out,
  output wire [7:0]  uio_oe,
  output wire [7:0]  uio,
  output wire [23:0] pads,
  input  wire [4:0]  probe_sel0,
  input  wire [4:0]  probe_sel1,
  input  wire [4:0]  probe_sel2,
  input  wire [4:0]  probe_sel3,
  output wire        probe0,
  output wire        probe1,
  output wire        probe2,
  output wire        probe3,
  // sub-core status lines (to sys_ctrl on the chip)
  output wire [1:0]  halted_o,
  output wire [1:0]  err_o,
  output wire [1:0]  ntf_o,
  output wire [1:0]  fa_space_o,
  output wire [1:0]  fb_ne_o
);

  // ---- address decode
  wire sel_sc0 = bus_addr[15:7] == 9'h020;      // 0x1000-0x107F
  wire sel_sc1 = bus_addr[15:7] == 9'h021;      // 0x1080-0x10FF
  wire sel_pl  = bus_addr[15:5] == 11'h0C0;     // 0x1800-0x181F

  wire [1:0] sc_req = {bus_req & sel_sc1, bus_req & sel_sc0};
  wire       pl_req = bus_req & sel_pl;

  reg [1:0] rsel_q;                             // target of the last read
  always @(posedge clk or negedge rst_n)
    if (!rst_n)       rsel_q <= 2'd0;
    else if (bus_req) rsel_q <= sel_sc0 ? 2'd1 : sel_sc1 ? 2'd2 : sel_pl ? 2'd3 : 2'd0;

  // ---- DUT
  wire [31:0] sc_rdata;
  wire [15:0] pl_rdata;
  wire [11:0] q, qoe;
  wire [15:0] tap;
  wire [1:0]  tap_oe;
  wire [3:0]  sig;
  wire [2:0]  tick;
  wire [15:0] pl_in, pl_in_r;
  wire [7:1]  pl_uo;

  /* verilator lint_off PINCONNECTEMPTY */
  sc_pair #(.PAIR(0)) u_pair (
    .clk(clk), .rst_n(rst_n),
    .req_i(sc_req), .dir_i(bus_we), .addr_i(bus_addr[6:0]), .wdata_i(bus_wdata),
    .wready_o(), .rready_o(), .rdata_o(sc_rdata),
    .in_i(pl_in), .in_r_i(pl_in_r), .q_o(q), .qoe_o(qoe), .tap_o(tap), .tap_oe_o(tap_oe),
    .run_i(run_i), .halt_i(halt_i), .tick_i(tick),
    .fa_space_o(fa_space_o), .fb_ne_o(fb_ne_o), .ntf_o(ntf_o),
    .halted_o(halted_o), .err_o(err_o),
    .sig_o(sig), .sig_i({4'd0, sig})
  );

  pin_layer u_pl (
    .clk(clk), .rst_n(rst_n),
    .req_i(pl_req), .dir_i(bus_we), .addr_i(bus_addr[4:0]), .wdata_i(bus_wdata),
    .wready_o(), .rready_o(), .rdata_o(pl_rdata),
    .ui_in(ui_in), .uio_in(uio), .miso_i(1'b0),
    .uo_out(pl_uo), .uio_out(uio_out), .uio_oe(uio_oe),
    .sc_q_i({12'd0, q}), .sc_qoe_i({12'd0, qoe}),
    .tap0_i(tap[7:0]), .tap0_oe_i(tap_oe[0]), .tap2_i(8'd0), .tap2_oe_i(1'b0),
    .irq_i(1'b0),
    .in_o(pl_in), .in_r_o(pl_in_r)
  );
  /* verilator lint_on PINCONNECTEMPTY */

  sys_ctrl_psc u_psc (.clk(clk), .rst_n(rst_n), .restart_i(1'b0), .tick_o(tick));

  assign bus_rdata = rsel_q == 2'd1 ? sc_rdata[15:0]
                   : rsel_q == 2'd2 ? sc_rdata[31:16]
                   : rsel_q == 2'd3 ? pl_rdata : 16'd0;

  // ---- pads
  assign uo_out = {pl_uo, 1'b0};
  assign uio    = (uio_out | ~uio_oe) & (ext_uio_out | ~ext_uio_oe);   // wired-AND, pull-up
  assign pads   = {uio, uo_out, ui_in};

  assign probe0 = pads[probe_sel0];
  assign probe1 = pads[probe_sel1];
  assign probe2 = pads[probe_sel2];
  assign probe3 = pads[probe_sel3];

  /* verilator lint_off UNUSEDSIGNAL */
  wire unused_ok = &{1'b0, tap[15:8], tap_oe[1]};
  /* verilator lint_on UNUSEDSIGNAL */

endmodule

// fv_pin_layer: formal top for pin_layer. Holds the clock/reset assumptions,
// instantiates the interface and e2e property modules, and is bound to every
// pin_layer instance. Ports have the same names, widths and order as the RTL
// (all inputs here, as it only observes). Testplan: ../testplan/pin_layer_fv_testplan.md

module fv_pin_layer (
  // Clock and reset
  input  wire        clk,
  input  wire        rst_n,         // active low, async assert, sync release (G-02)

  // Bus target (sysbus), window 0x1800-0x181F; never waits
  input  wire        req_i,
  input  wire        dir_i,         // 1 = write, 0 = read
  input  wire [4:0]  addr_i,
  input  wire [15:0] wdata_i,
  input  wire        wready_o,      // tied 1 (BUS-06)
  input  wire        rready_o,      // tied 1
  input  wire [15:0] rdata_o,       // valid in the clock after a read (W+1)

  // TT pins. ui_in and uio_in are asynchronous to clk (P3).
  input  wire [7:0]  ui_in,
  input  wire [7:0]  uio_in,
  input  wire        miso_i,        // host link MISO (uo_out[0] at the top level)
  input  wire [7:1]  uo_out,        // pads 0-6 (uo1-uo7)
  input  wire [7:0]  uio_out,       // pads 7-14 (uio0-uio7)
  input  wire [7:0]  uio_oe,

  // Output sources (sub-cores, sys_ctrl), all from flops
  input  wire [23:0] sc_q_i,        // bit 6n+k = sub-core n output Ok
  input  wire [23:0] sc_qoe_i,      // its drive enable
  input  wire [7:0]  tap0_i,        // SC0 SA taps
  input  wire        tap0_oe_i,
  input  wire [7:0]  tap2_i,        // SC2 SA taps
  input  wire        tap2_oe_i,
  input  wire        irq_i,         // host IRQ level from sys_ctrl

  // To every sub-core
  input  wire [15:0] in_o,          // IN
  input  wire [15:0] in_r_o         // IN_R = IN one clock later
);

  // ---------------------------------------------------------------------------
  // clk, rst_n
  // ---------------------------------------------------------------------------

  // Every input except clk, rst_n and the asynchronous pads ui_in, uio_in
  logic [90:0] fv_in;
  assign fv_in = {req_i, dir_i, addr_i, wdata_i, miso_i, sc_q_i, sc_qoe_i,
                  tap0_i, tap0_oe_i, tap2_i, tap2_oe_i, irq_i};

  // sby runs with multiclock on: clk is an input and each solver step is half a clk
  // period. The fv_gclk_* flops hold the values of the previous solver step: the
  // .sby turns them into global-clock flops (formalff -clk2ff), as read_slang has
  // no $global_clock.
  logic        fv_gclk_clk   = 1'b0;
  logic        fv_gclk_rst_n = 1'b0;
  logic [90:0] fv_gclk_in;
  always_ff @(posedge clk) begin
    fv_gclk_clk   <= clk;
    fv_gclk_rst_n <= rst_n;
    fv_gclk_in    <= fv_in;
  end

  // Rising edge of clk in this solver step
  logic fv_clk_rise;
  assign fv_clk_rise = clk && !fv_gclk_clk;

  always_comb begin
    // clk is the only clock: it toggles in every solver step, so flops change on
    // its rising edge and latches only while it is high (G-01, G-06, Impl spec §2, §7, D-PL-3)
    asm_4001_clk_toggles: assume (clk != fv_gclk_clk);

    // Every input other than clk, rst_n, ui_in and uio_in changes only right after a
    // rising edge of clk; ui_in and uio_in may change at any time (G-01, Impl spec §3
    // port timing, §7, Integration spec §3.1 port timing)
    if (!fv_clk_rise) asm_4002_inputs_change_after_rise: assume (fv_in == fv_gclk_in);

    // rst_n returns to 1 only right after a rising edge of clk (G-02, Impl spec §3,
    // Integration spec §4.1, D-TOP-5)
    if (rst_n && !fv_gclk_rst_n) asm_4004_reset_release_after_rise: assume (fv_clk_rise);
  end

  // First-clock flag: 1 only in the first clock of the trace
  logic fv_first_clk = 1'b1;
  always_ff @(posedge clk) fv_first_clk <= 1'b0;

  // rst_n is 0 in the first clock (G-02, Impl spec §4.0, §7)
  asm_4003_reset_in_first_clk: assume property(
    @(posedge clk)
      fv_first_clk -> !rst_n
  );

  // 4004: after the first clock rst_n may go to 0 at any time. No code beyond the
  // release rule above: rst_n is a free input.

  // ---------------------------------------------------------------------------
  // Property modules
  // ---------------------------------------------------------------------------

  // Sysbus interface properties
  fv_pin_layer_sysbus_if u_fv_pin_layer_sysbus_if (.*);

  // Host_link interface properties (MISO)
  fv_pin_layer_host_link_if u_fv_pin_layer_host_link_if (.*);

  // Subcore interface properties: output sources, IN / IN_R
  fv_pin_layer_subcore_if u_fv_pin_layer_subcore_if (.*);

  // Sys_ctrl interface properties (IRQ)
  fv_pin_layer_sys_ctrl_if u_fv_pin_layer_sys_ctrl_if (.*);

  // Properties across the interfaces: bus window, pad outputs (TT pins), input
  // chain, data integrity. The TT pin rows (42xx) are here too: they need the
  // PAD_CFG writes of the bus.
  fv_pin_layer_e2e u_fv_pin_layer_e2e (.*);

endmodule

// Attach to every pin_layer; the RTL stays free of formal code
bind pin_layer fv_pin_layer u_fv_pin_layer (.*);

// fv_subcore: formal top for subcore. Holds the clock/reset assumptions,
// instantiates the interface and e2e property modules, and is bound to every
// subcore instance. Ports have the same names, widths and order as the RTL
// (all inputs here, as it only observes). Testplan: ../testplan/subcore_fv_testplan.md

module fv_subcore #(
  parameter IS_MASTER = 0,          // set per sby task with -G (1 = SC0 / SC2, 0 = SC1 / SC3)
  parameter FA_DEPTH  = 4,
  parameter NPAT      = 5
) (
  // Clock and reset
  input  wire        clk,
  input  wire        rst_n,         // active low, async assert, sync release (G-02)

  // Bus target (sysbus), window 0x1000 + 0x80*n; never waits
  input  wire        req_i,
  input  wire        dir_i,         // 1 = write, 0 = read
  input  wire [6:0]  addr_i,
  input  wire [15:0] wdata_i,
  input  wire        wready_o,      // tied 1 (BUS-06)
  input  wire        rready_o,      // tied 1
  input  wire [15:0] rdata_o,       // valid in the clock after a read (W+1)

  // Pin layer
  input  wire [15:0] in_i,          // IN
  input  wire [15:0] in_r_i,        // IN_R = IN one clock later
  input  wire [5:0]  q_o,
  input  wire [5:0]  qoe_o,
  input  wire [7:0]  tap_o,         // SA taps (IS_MASTER), else 0
  input  wire        tap_oe_o,

  // Sys_ctrl
  input  wire        run_i,         // RUN_MASK run strobe
  input  wire        halt_i,        // RUN_MASK halt strobe
  input  wire [2:0]  tick_i,        // prescaler ticks /16, /256, /4096
  input  wire        fa_space_o,
  input  wire        fb_ne_o,
  input  wire        ntf_o,
  input  wire        halted_o,
  input  wire        err_o,

  // SIG lines (sub-cores)
  input  wire [1:0]  sig_o,
  input  wire [7:0]  sig_i,         // {sig_o of SC3, SC2, SC1, SC0}

  // Pair crossing, master side (IS_MASTER = 1)
  input  wire [31:0] p_lo_i,
  input  wire [31:0] p_hi_i,
  input  wire [1:0]  split_o,
  input  wire [2:0]  mstate_o,
  input  wire        mheff_o,

  // Pair crossing, partner side (IS_MASTER = 0)
  input  wire [1:0]  m_split_i,
  input  wire [2:0]  m_state_i,
  input  wire        m_heff_i,
  input  wire [31:0] lo_o,
  input  wire [31:0] hi_o
);

  // ---------------------------------------------------------------------------
  // clk, rst_n
  // ---------------------------------------------------------------------------

  // Every input except clk and rst_n
  logic [139:0] fv_in;
  assign fv_in = {req_i, dir_i, addr_i, wdata_i, in_i, in_r_i, run_i, halt_i, tick_i,
                  sig_i, p_lo_i, p_hi_i, m_split_i, m_state_i, m_heff_i};

  // sby runs with multiclock on: clk is an input and each solver step is half a clk
  // period. The fv_gclk_* flops hold the values of the previous solver step: the
  // .sby turns them into global-clock flops (formalff -clk2ff), as read_slang has
  // no $global_clock.
  logic         fv_gclk_clk   = 1'b0;
  logic         fv_gclk_rst_n = 1'b0;
  logic [139:0] fv_gclk_in;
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
    // its rising edge and latches only while it is high (G-01, G-06, Impl spec §7, D-CG-1)
    asm_3001_clk_toggles: assume (clk != fv_gclk_clk);

    // Every input other than clk and rst_n changes only right after a rising edge
    // of clk (G-01, Impl spec §3 port timing, §7)
    if (!fv_clk_rise) asm_3002_inputs_change_after_rise: assume (fv_in == fv_gclk_in);

    // rst_n returns to 1 only right after a rising edge of clk (G-02, Impl spec §3, D-TOP-5)
    if (rst_n && !fv_gclk_rst_n) asm_3004_reset_release_after_rise: assume (fv_clk_rise);
  end

  // First-clock flag: 1 only in the first clock of the trace
  logic fv_first_clk = 1'b1;
  always_ff @(posedge clk) fv_first_clk <= 1'b0;

  // rst_n is 0 in the first clock (G-02, Impl spec §4.15, §7)
  asm_3003_reset_in_first_clk: assume property(
    @(posedge clk)
      fv_first_clk -> !rst_n
  );

  // 3004: after the first clock rst_n may go to 0 at any time (also while running or
  // mid-shift). No code beyond the release rule above: rst_n is a free input.

  // ---------------------------------------------------------------------------
  // Property modules
  // ---------------------------------------------------------------------------

  // Sysbus interface properties
  fv_subcore_sysbus_if u_fv_subcore_sysbus_if (.*);

  // Sys_ctrl interface properties
  fv_subcore_sys_ctrl_if u_fv_subcore_sys_ctrl_if (.*);

  // Pin layer interface properties
  fv_subcore_pin_layer_if #(.IS_MASTER(IS_MASTER)) u_fv_subcore_pin_layer_if (.*);

  // Sub-core interface properties: SIG lines and pair crossing
  fv_subcore_subcore_if #(.IS_MASTER(IS_MASTER)) u_fv_subcore_subcore_if (.*);

  // Properties across the interfaces: bus window, run control, sequencer, datapath,
  // output stage, programming rules
  fv_subcore_e2e #(.IS_MASTER(IS_MASTER)) u_fv_subcore_e2e (.*);

endmodule

// Attach to every subcore; the RTL stays free of formal code
bind subcore fv_subcore #(.IS_MASTER(IS_MASTER), .FA_DEPTH(FA_DEPTH), .NPAT(NPAT)) u_fv_subcore (.*);

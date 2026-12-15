// fv_sys_ctrl: formal top for sys_ctrl. Holds the clock/reset assumptions,
// instantiates the interface and e2e property modules, and is bound to every
// sys_ctrl instance. Ports have the same names, widths and order as the RTL
// (all inputs here, as it only observes). Testplan: ../testplan/sys_ctrl_fv_testplan.md

module fv_sys_ctrl (
  // Clock and reset
  input  wire        clk,
  input  wire        rst_n,          // synchronised at chip level (G-02)

  // Bus target, 0x1C00-0x1C0F (sysbus): accepted in every clock with req_i = 1
  input  wire        req_i,
  input  wire        dir_i,          // 1 = write, 0 = read
  input  wire [15:0] addr_i,         // offset = addr_i[3:0]
  input  wire [15:0] wdata_i,
  input  wire        wready_o,
  input  wire        rready_o,
  input  wire [15:0] rdata_o,        // valid in the clock after an accepted read

  // Main core (main_ss)
  input  wire        mc_run_o,
  input  wire        mc_halt_i,      // HALT instruction executes this clock
  input  wire        mc_irq_i,       // IRQ instruction executes this clock
  input  wire [15:0] wait_o,         // WAIT vector
  input  wire        crc_idle_i,
  input  wire        bs_valid_i,

  // Sub-cores (bit n = SCn)
  input  wire [3:0]  sc_run_o,
  input  wire [3:0]  sc_halt_o,
  input  wire [2:0]  tick_o,         // [0] /16, [1] /256, [2] /4096
  input  wire [3:0]  sc_fa_space_i,
  input  wire [3:0]  sc_fb_ne_i,
  input  wire [3:0]  sc_ntf_i,
  input  wire [3:0]  sc_halted_i,
  input  wire [3:0]  sc_err_i,

  // Pin layer
  input  wire        irq_o           // pad source 2
);

  // ---------------------------------------------------------------------------
  // clk, rst_n
  // ---------------------------------------------------------------------------

  // 5001: clk is the only clock (G-01, Impl spec §3, §8). No code: sby runs without
  // multiclock, so every state change is on the rising edge of clk.

  // First-clock flag: 1 only in the first clock of the trace
  logic fv_first_clk = 1'b1;
  always_ff @(posedge clk) fv_first_clk <= 1'b0;

  // rst_n is 0 in the first clock (G-02, Impl spec §3, §8)
  asm_5002_reset_in_first_clk: assume property(
    @(posedge clk)
      fv_first_clk -> !rst_n
  );

  // 5003: after the first clock rst_n is free (any clock, also while the prescaler
  // counts or a strobe is out) (G-02, Impl spec §2, §8, Integration spec §4.1,
  // D-TOP-5). No code: a free input already does this, and inputs only change on
  // clk edges.

  // ---------------------------------------------------------------------------
  // Property modules
  // ---------------------------------------------------------------------------

  // Sysbus (bus target port) properties
  fv_sys_ctrl_sysbus_if u_fv_sys_ctrl_sysbus_if (.*);

  // Main_ss (main-core run flop) properties
  fv_sys_ctrl_main_ss_if u_fv_sys_ctrl_main_ss_if (.*);

  // Sub-core (strobes, ticks, status) properties
  fv_sys_ctrl_subcore_if u_fv_sys_ctrl_subcore_if (.*);

  // Pin layer (IRQ level) properties
  fv_sys_ctrl_pin_layer_if u_fv_sys_ctrl_pin_layer_if (.*);

  // Properties across the ports: register window, run control, prescaler, IRQ,
  // doorbell, WAIT vector
  fv_sys_ctrl_e2e u_fv_sys_ctrl_e2e (.*);

endmodule

// Attach to every sys_ctrl; the RTL stays free of formal code
bind sys_ctrl fv_sys_ctrl u_fv_sys_ctrl (.*);

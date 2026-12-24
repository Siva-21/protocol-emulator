// fv_sys_ctrl_e2e: properties of sys_ctrl across its ports: register window (read
// data in the clock after the accept, W+1, ignored writes, no read side effects,
// tied-off bits), main-core and sub-core run control, prescaler restart, IRQ,
// doorbell and the WAIT vector bit map.
// Testplan: ../testplan/sys_ctrl_fv_testplan.md
// Note: yosys-slang takes boolean properties only, so "a |-> b" is written
// "a -> b" and "a |=> b" is written "$past(a) -> b".

module fv_sys_ctrl_e2e (
  input logic        clk,
  input logic        rst_n,
  input logic        req_i,
  input logic        dir_i,
  input logic [15:0] addr_i,
  input logic [15:0] wdata_i,
  input logic        wready_o,
  input logic        rready_o,
  input logic [15:0] rdata_o,
  input logic        mc_run_o,
  input logic        mc_halt_i,
  input logic        mc_irq_i,
  input logic [15:0] wait_o,
  input logic        crc_idle_i,
  input logic        bs_valid_i,
  input logic [3:0]  sc_run_o,
  input logic [3:0]  sc_halt_o,
  input logic [2:0]  tick_o,
  input logic [3:0]  sc_fa_space_i,
  input logic [3:0]  sc_fb_ne_i,
  input logic [3:0]  sc_ntf_i,
  input logic [3:0]  sc_halted_i,
  input logic [3:0]  sc_err_i,
  input logic        irq_o
);

  // ---------------------------------------------------------------------------
  // Helper logic: bus decode (Impl spec §1.3, §2.1 accept rule)
  // ---------------------------------------------------------------------------

  // Access accepted this clock: req_i = 1 out of reset (ready tied 1, D-6)
  logic fv_acc, fv_wr, fv_rd;
  assign fv_acc = rst_n && req_i;
  assign fv_wr  = fv_acc && dir_i;
  assign fv_rd  = fv_acc && !dir_i;

  // Offset: addr_i[3:0] only (Impl spec §2.1)
  logic [3:0] fv_off;
  assign fv_off = addr_i[3:0];

  // Accepted writes per register (Impl spec §1.3)
  logic fv_wr_sys, fv_wr_rm, fv_wr_irq, fv_wr_db, fv_wr_nop;
  assign fv_wr_sys = fv_wr && fv_off == 4'h1;   // SYS_CTRL
  assign fv_wr_rm  = fv_wr && fv_off == 4'h2;   // RUN_MASK
  assign fv_wr_irq = fv_wr && fv_off == 4'h3;   // IRQ
  assign fv_wr_db  = fv_wr && fv_off == 4'h4;   // DOORBELL
  // ID, EVENTS, unused offsets 0x6-0xF: write ignored (5508)
  assign fv_wr_nop = fv_wr && (fv_off == 4'h0 || fv_off == 4'h5 || fv_off >= 4'h6);

  // Restart write: SYS_CTRL with wdata_i[2] = 1 (Impl spec §1.3, §7.2)
  logic fv_restart;
  assign fv_restart = fv_wr_sys && wdata_i[2];

  // Set once reset has been released (initialized, so a cover cannot be hit by the
  // arbitrary start values of the helper flops in the first clock)
  logic fv_rst_released = 1'b0;
  always_ff @(posedge clk) if (rst_n) fv_rst_released <= 1'b1;

  // ---------------------------------------------------------------------------
  // Helper logic: tick period counter (as fv_sys_ctrl_subcore_if.sv, for 5508,
  // 5509, 5702)
  // ---------------------------------------------------------------------------

  // Clocks since the last reset release or the last clock with tick_o = 3'b111;
  // fv_tick_ref = 1 in the first clock after reset release (count 0, no tick due)
  logic [11:0] fv_tick_c;
  logic        fv_tick_ref;
  always_ff @(posedge clk) begin
    fv_tick_ref <= !rst_n;
    if (!rst_n)                 fv_tick_c <= 12'd0;
    else if (tick_o == 3'b111)  fv_tick_c <= 12'd1;
    else                        fv_tick_c <= fv_tick_c + 12'd1;
  end

  // The natural /4096 tick is due (all 12 bits zero, SYS-03): all three ticks pulse
  logic fv_tick4096_due;
  assign fv_tick4096_due = fv_tick_c == 12'd0 && !fv_tick_ref;

  // ---------------------------------------------------------------------------
  // Helper logic: read scoreboard (Impl spec §1.3, §2.1, §5.6 text, §7.1, T6)
  // ---------------------------------------------------------------------------

  // An accepted read in the previous clock (this clock is W+1) and its offset
  logic       fv_rd_q = 1'b0;
  logic [3:0] fv_rd_off_q;
  always_ff @(posedge clk) begin
    if (!rst_n) fv_rd_q <= 1'b0;
    else        fv_rd_q <= fv_rd;
    fv_rd_off_q <= fv_off;
  end

  // Expected read data in W+1 by offset, from the read map (Impl spec §1.3) and the
  // ports in W+1 (the state at the start of W+1, §5.6 text)
  logic [15:0] fv_exp_rdata;
  always_comb begin
    case (fv_rd_off_q)
      4'h0:    fv_exp_rdata = 16'h5010;                          // ID (M-2)
      4'h1:    fv_exp_rdata = {14'd0, !mc_run_o, mc_run_o};      // SYS_CTRL: [1] halted, [0] running
      4'h2:    fv_exp_rdata = {8'd0, sc_halted_i, ~sc_halted_i}; // RUN_MASK: [7:4] halted, [3:0] running
      4'h3:    fv_exp_rdata = {15'd0, irq_o};                    // IRQ
      4'h4:    fv_exp_rdata = {15'd0, wait_o[12]};               // DOORBELL
      4'h5:    fv_exp_rdata = wait_o;                            // EVENTS
      default: fv_exp_rdata = 16'h0000;                          // unused 0x6-0xF
    endcase
  end

  // ---------------------------------------------------------------------------
  // Helper logic: no effect in W+1 (5508, 5509)
  // ---------------------------------------------------------------------------

  // The outputs in W+1 are what they would be with no access in W: no strobe, no
  // restart (tick_o = 3'b111 only when the /4096 tick is due), mc_run_o and irq_o
  // changed only by their own instruction inputs in W (Impl spec §6, §5.4 text), the
  // doorbell unchanged. Later clocks are covered by 5604, 5702, 5803 and 5804.

  // Values of the previous clock (W)
  logic fv_mc_run_q, fv_mc_halt_q, fv_irq_q, fv_mc_irq_q, fv_db_out_q;
  always_ff @(posedge clk) begin
    fv_mc_run_q  <= mc_run_o;
    fv_mc_halt_q <= mc_halt_i;
    fv_irq_q     <= irq_o;
    fv_mc_irq_q  <= mc_irq_i;
    fv_db_out_q  <= wait_o[12];
  end

  logic fv_no_effect;
  assign fv_no_effect = sc_run_o == 4'd0 && sc_halt_o == 4'd0
                     && (tick_o != 3'b111 || fv_tick4096_due)
                     && mc_run_o == (fv_mc_run_q && !fv_mc_halt_q)
                     && irq_o == (fv_irq_q || fv_mc_irq_q)
                     && wait_o[12] == fv_db_out_q;

  // ---------------------------------------------------------------------------
  // Helper logic: keyed comparison for 5510 and 5511 (single trace, as fv_sysbus
  // 2502): two accesses with the same key must give the same outputs in W+1
  // ---------------------------------------------------------------------------

  // The effect of an access in W on the outputs in W+1 is decided by the access and
  // by mc_halt_i, mc_irq_i and the state in W (mc_run_o, irq_o, doorbell)
  logic [4:0] fv_state;
  assign fv_state = {mc_halt_i, mc_irq_i, mc_run_o, irq_o, wait_o[12]};

  // Defined write data field of the addressed register (Impl spec §1.3):
  // SYS_CTRL [2:0], RUN_MASK [7:0], IRQ [0], DOORBELL [0]; nothing elsewhere
  logic [7:0] fv_wd_def;
  always_comb begin
    case (fv_off)
      4'h1:      fv_wd_def = {5'd0, wdata_i[2:0]};
      4'h2:      fv_wd_def = wdata_i[7:0];
      4'h3, 4'h4: fv_wd_def = {7'd0, wdata_i[0]};
      default:   fv_wd_def = 8'd0;
    endcase
  end

  // Outputs in W+1 that an access can change; tick_o only as "restart" (3'b111),
  // and only compared in clocks where the natural /4096 tick is not due
  logic [11:0] fv_eff;
  assign fv_eff = {mc_run_o, irq_o, wait_o[12], sc_run_o, sc_halt_o, tick_o == 3'b111};

  // Symbolic keys: any value, chosen at the start and then constant
  // (no reset, holds itself; read_slang ignores (* anyconst *))
  // 5510: offset, dir, all wdata bits, state (addr_i[15:4] left out)
  // 5511: all addr bits, dir, defined wdata field, state (unused wdata bits left out)
  logic [25:0] fv_key_a;
  logic [29:0] fv_key_d;
  always_ff @(posedge clk) begin
    fv_key_a <= fv_key_a;
    fv_key_d <= fv_key_d;
  end

  logic fv_hit_a, fv_hit_d;
  assign fv_hit_a = fv_acc && {fv_off, dir_i, wdata_i, fv_state} == fv_key_a;
  assign fv_hit_d = fv_acc && {addr_i, dir_i, fv_wd_def, fv_state} == fv_key_d;

  // Key hit in the previous clock (this clock is W+1), with its addr_i and wdata_i
  // (these only for the covers)
  logic        fv_hit_a_q = 1'b0;
  logic        fv_hit_d_q = 1'b0;
  logic [15:0] fv_addr_q, fv_wdata_q;
  always_ff @(posedge clk) begin
    if (!rst_n) begin
      fv_hit_a_q <= 1'b0;
      fv_hit_d_q <= 1'b0;
    end else begin
      fv_hit_a_q <= fv_hit_a;
      fv_hit_d_q <= fv_hit_d;
    end
    fv_addr_q  <= addr_i;
    fv_wdata_q <= wdata_i;
  end

  // First W+1 of each key (natural /4096 tick not due): its outputs, and the addr_i /
  // wdata_i it had (these only for the covers)
  logic        fv_seen_a, fv_seen_d;
  logic [11:0] fv_ref_a, fv_ref_d;
  logic [15:0] fv_ref_addr_a, fv_ref_wdata_d;
  always_ff @(posedge clk) begin
    if (!rst_n) begin
      fv_seen_a <= 1'b0;
      fv_seen_d <= 1'b0;
    end else begin
      if (fv_hit_a_q && !fv_tick4096_due && !fv_seen_a) begin
        fv_seen_a     <= 1'b1;
        fv_ref_a      <= fv_eff;
        fv_ref_addr_a <= fv_addr_q;
      end
      if (fv_hit_d_q && !fv_tick4096_due && !fv_seen_d) begin
        fv_seen_d      <= 1'b1;
        fv_ref_d       <= fv_eff;
        fv_ref_wdata_d <= fv_wdata_q;
      end
    end
  end

  // ---------------------------------------------------------------------------
  // Helper logic: doorbell shadow (Impl spec §1.3, S-4a, §7.6)
  // ---------------------------------------------------------------------------

  // wdata_i[0] of the last accepted DOORBELL write; 0 after reset
  logic fv_db = 1'b0;
  always_ff @(posedge clk)
    if (!rst_n)        fv_db <= 1'b0;
    else if (fv_wr_db) fv_db <= wdata_i[0];

  // ---------------------------------------------------------------------------
  // rdata_o
  // ---------------------------------------------------------------------------

  // In the clock after an accepted read, rdata_o is that read's data (Impl spec
  // §2.1, §5.6 text, §7.1, T6, BUS-02, D-SYS-10, Sysbus spec bus protocol).
  // Mirrors 2402 of fv_sysbus.
  ast_5103_rdata_after_accept: assert property(
    @(posedge clk) disable iff (!rst_n)
      fv_rd_q -> (rdata_o == fv_exp_rdata)
  );

  // An ID read (offset 0x0) returns 0x5010 (Impl spec §1.3, M-2, T1)
  ast_5501_id_read: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_q && fv_rd_off_q == 4'h0) -> (rdata_o == 16'h5010)
  );

  // A SYS_CTRL read (offset 0x1) returns mc_run_o of W+1 in bit 0, its inverse in
  // bit 1, 0 in bits 15:2 (Impl spec §1.3, A-CHG-4, §7.4, T3, T5)
  ast_5502_sys_ctrl_read: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_q && fv_rd_off_q == 4'h1) -> (rdata_o == {14'd0, !mc_run_o, mc_run_o})
  );

  // A RUN_MASK read (offset 0x2) returns NOT sc_halted_i[n] of W+1 in bit n and
  // sc_halted_i[n] in bit 4 + n, 0 in bits 15:8 (Impl spec §1.3, A-CHG-4, §7.3, R-5, T3)
  ast_5503_run_mask_read: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_q && fv_rd_off_q == 4'h2) -> (rdata_o == {8'd0, sc_halted_i, ~sc_halted_i})
  );

  // An IRQ read (offset 0x3) returns irq_o of W+1 in bit 0, 0 in bits 15:1
  // (Impl spec §1.3, §5.4 text, T6)
  ast_5504_irq_read: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_q && fv_rd_off_q == 4'h3) -> (rdata_o == {15'd0, irq_o})
  );

  // A DOORBELL read (offset 0x4) returns wait_o[12] of W+1 in bit 0, 0 in bits 15:1
  // (Impl spec §1.3, S-4a, T7)
  ast_5505_doorbell_read: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_q && fv_rd_off_q == 4'h4) -> (rdata_o == {15'd0, wait_o[12]})
  );

  // An EVENTS read (offset 0x5) returns wait_o of W+1, all 16 bits in the same order
  // (Impl spec §1.3, §5.5 text, A-CHG-7, T6, T8)
  ast_5506_events_read: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_q && fv_rd_off_q == 4'h5) -> (rdata_o == wait_o)
  );

  // A read of an unused offset (0x6-0xF) returns 0 (Impl spec §1.3, T1)
  ast_5507_unused_read_zero: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_q && fv_rd_off_q >= 4'h6) -> (rdata_o == 16'h0000)
  );

  // A write to ID, EVENTS or an unused offset changes nothing (Impl spec §1.3
  // "ignored", T1). Single trace (testplan: two-copy check): the outputs in W+1 are
  // those of no access in W; later clocks by 5604, 5702, 5803, 5804.
  ast_5508_ignored_write_no_effect: assert property(
    @(posedge clk) disable iff (!rst_n)
      $past(fv_wr_nop) -> fv_no_effect
  );

  // A read changes nothing (Impl spec §1.3 "No read has a side effect", §2.1 accept
  // rule, T0). Single trace (testplan: two-copy check), as 5508.
  ast_5509_read_no_effect: assert property(
    @(posedge clk) disable iff (!rst_n)
      $past(fv_rd) -> fv_no_effect
  );

  // addr_i[15:4] has no effect (Impl spec §2.1, T0). Single trace (testplan: two-copy
  // check): accesses that differ only in addr_i[15:4] give the same outputs in W+1.
  // rdata_o: 5501-5507 decode addr_i[3:0] only, with addr_i[15:4] free.
  ast_5510_upper_addr_no_effect: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_hit_a_q && fv_seen_a && !fv_tick4096_due) -> (fv_eff == fv_ref_a)
  );

  // Write data bits outside a register's defined field have no effect: SYS_CTRL
  // [15:3], RUN_MASK [15:8], IRQ [15:1], DOORBELL [15:1] (Impl spec §1.3, §2.1, T0).
  // Single trace (testplan: two-copy check), as 5510.
  ast_5511_unused_wdata_no_effect: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_hit_d_q && fv_seen_d && !fv_tick4096_due) -> (fv_eff == fv_ref_d)
  );

  // ---------------------------------------------------------------------------
  // mc_run_o
  // ---------------------------------------------------------------------------

  // A SYS_CTRL write with [0] = 1 and [1] = 0 in W, mc_halt_i = 0 in W, gives
  // mc_run_o = 1 in W+1 (MC-05, Impl spec §1.3, §6, §7.4, T3, T5, D-SYS-7)
  ast_5601_mc_run_by_sys_ctrl: assert property(
    @(posedge clk) disable iff (!rst_n)
      $past(fv_wr_sys && wdata_i[0] && !wdata_i[1] && !mc_halt_i) -> mc_run_o
  );

  // A SYS_CTRL write with [1] = 1 in W gives mc_run_o = 0 in W+1, also with [0] = 1
  // (halt wins) (MC-05, Impl spec §1.3, §6, §7.4, S-2, R-1, T5)
  ast_5602_mc_halt_by_sys_ctrl: assert property(
    @(posedge clk) disable iff (!rst_n)
      $past(fv_wr_sys && wdata_i[1]) -> !mc_run_o
  );

  // mc_halt_i = 1 in H gives mc_run_o = 0 in H+1, also with a SYS_CTRL run write in H
  // (MC-05, Impl spec §6, §7.4, T3, T5, D-SYS-8)
  ast_5603_mc_halt_by_instr: assert property(
    @(posedge clk) disable iff (!rst_n)
      $past(mc_halt_i) -> !mc_run_o
  );

  // mc_run_o changes only after a SYS_CTRL write with [0] or [1] = 1 or after
  // mc_halt_i = 1 (Impl spec §6 state table, §1.3 "0 bits do nothing", T3)
  ast_5604_mc_run_stable_otherwise: assert property(
    @(posedge clk) disable iff (!rst_n)
      !$past((fv_wr_sys && (wdata_i[0] || wdata_i[1])) || mc_halt_i) -> $stable(mc_run_o)
  );

  // ---------------------------------------------------------------------------
  // sc_run_o, sc_halt_o
  // ---------------------------------------------------------------------------

  // sc_run_o[n] = 1 exactly in the clock after an accepted RUN_MASK write with
  // wdata_i[n] = 1 and wdata_i[4 + n] = 0 (SYS-02, SB-03, Impl spec §1.3, §5.2 text,
  // §6, §7.3, T2, T3, D-3)
  ast_5605_run_strobe: assert property(
    @(posedge clk) disable iff (!rst_n)
      sc_run_o == $past({4{fv_wr_rm}} & wdata_i[3:0] & ~wdata_i[7:4])
  );

  // sc_halt_o[n] = 1 exactly in the clock after an accepted RUN_MASK write with
  // wdata_i[4 + n] = 1, whatever wdata_i[n] is (halt wins) (SYS-02, SB-03, Impl spec
  // §1.3, §5.2 text, §6, §7.3, S-2, R-1, T3, D-3)
  ast_5606_halt_strobe: assert property(
    @(posedge clk) disable iff (!rst_n)
      sc_halt_o == $past({4{fv_wr_rm}} & wdata_i[7:4])
  );

  // ---------------------------------------------------------------------------
  // tick_o
  // ---------------------------------------------------------------------------

  // A restart write in W gives tick_o = 3'b111 in W+1, whatever wdata_i[1:0] is
  // (SYS-03, Impl spec §1.3, §7.2, D-2, T1, T2)
  ast_5701_restart_ticks: assert property(
    @(posedge clk) disable iff (!rst_n)
      $past(fv_restart) -> (tick_o == 3'b111)
  );

  // tick_o = 3'b111 only in the clock after a restart write or when the /4096 tick is
  // due (SYS-03, Impl spec §5.1 text, §8 "Only SYS_CTRL[2] changes its phase", T2)
  ast_5702_all_ticks_only_restart_or_due: assert property(
    @(posedge clk) disable iff (!rst_n)
      (tick_o == 3'b111) -> ($past(fv_restart) || fv_tick4096_due)
  );

  // ---------------------------------------------------------------------------
  // irq_o
  // ---------------------------------------------------------------------------

  // mc_irq_i = 1 in X gives irq_o = 1 in X+1, also with an IRQ clear write in X (set
  // wins) (SYS-04, Impl spec §5.4 text, §7.5, S-4c, R-4, T4, T6). Possibly too
  // strict (testplan): also checked while mc_run_o = 0, as mc_irq_i is free.
  // X is a clock out of reset (in a reset clock the IRQ flop is held at 0).
  ast_5801_irq_set: assert property(
    @(posedge clk) disable iff (!rst_n)
      $past(rst_n && mc_irq_i) -> irq_o
  );

  // An IRQ write with wdata_i[0] = 1 in W, mc_irq_i = 0 in W, gives irq_o = 0 in W+1
  // (Impl spec §1.3, A-CHG-3, §7.5, T4, T6)
  ast_5802_irq_clear: assert property(
    @(posedge clk) disable iff (!rst_n)
      $past(fv_wr_irq && wdata_i[0] && !mc_irq_i) -> !irq_o
  );

  // irq_o changes only after mc_irq_i = 1 or an IRQ write with wdata_i[0] = 1 (a write
  // of 0 does nothing) (Impl spec §1.3, §5.4 text, R-4, T6)
  ast_5803_irq_stable_otherwise: assert property(
    @(posedge clk) disable iff (!rst_n)
      !$past(mc_irq_i || (fv_wr_irq && wdata_i[0])) -> $stable(irq_o)
  );

  // ---------------------------------------------------------------------------
  // wait_o
  // ---------------------------------------------------------------------------

  // wait_o[12] is wdata_i[0] of the last accepted DOORBELL write, from W+1; 0 from
  // reset until then (Impl spec §1.3, S-4a, §7.6, T5, T6, T7, R-3)
  ast_5804_doorbell: assert property(
    @(posedge clk) disable iff (!rst_n)
      wait_o[12] == fv_db
  );

  // WAIT vector integrity, same clock: [3:0] sc_fa_space_i, [7:4] sc_fb_ne_i,
  // [11:8] sc_ntf_i, [13] crc_idle_i, [14] any sc_halted_i or sc_err_i bit,
  // [15] bs_valid_i, bit n of each group = SCn (SYS-05, SB-02, A-CHG-7, S-1, R-2,
  // D-4, Impl spec §5.5 text, T8, Architecture §5.1)
  ast_5805_wait_vector: assert property(
    @(posedge clk) disable iff (!rst_n)
      wait_o[3:0] == sc_fa_space_i && wait_o[7:4] == sc_fb_ne_i
      && wait_o[11:8] == sc_ntf_i && wait_o[13] == crc_idle_i
      && wait_o[14] == ((sc_halted_i | sc_err_i) != 4'd0)
      && wait_o[15] == bs_valid_i
  );

  // ---------------------------------------------------------------------------
  // Covers
  // ---------------------------------------------------------------------------

  // An ID read (5501)
  cov_5501_id_read: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rd_q && fv_rd_off_q == 4'h0
  );

  // A SYS_CTRL read with the main core running (5502, T3: 0x0001)
  cov_5502_sys_ctrl_read_running: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rd_q && fv_rd_off_q == 4'h1 && mc_run_o
  );

  // A RUN_MASK read with SC0 running and SC3 halted (5503)
  cov_5503_run_mask_read_mixed: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rd_q && fv_rd_off_q == 4'h2 && !sc_halted_i[0] && sc_halted_i[3]
  );

  // An IRQ read with IRQ set (5504)
  cov_5504_irq_read_set: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rd_q && fv_rd_off_q == 4'h3 && irq_o
  );

  // A DOORBELL read with the doorbell set (5505, T6)
  cov_5505_doorbell_read_set: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rd_q && fv_rd_off_q == 4'h4 && wait_o[12]
  );

  // An EVENTS read with bit 15 set (5506, A-CHG-7)
  cov_5506_events_read_bit15: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rd_q && fv_rd_off_q == 4'h5 && rdata_o[15]
  );

  // A read of the last unused offset (5507)
  cov_5507_unused_read: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rd_q && fv_rd_off_q == 4'hF
  );

  // A write to ID with all data bits set (5508)
  cov_5508_id_write: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_wr_nop && fv_off == 4'h0 && wdata_i == 16'hFFFF
  );

  // A write to EVENTS (5508)
  cov_5508_events_write: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_wr_nop && fv_off == 4'h5
  );

  // A read while the doorbell and IRQ are set (5509)
  cov_5509_read_with_state: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rd && wait_o[12] && irq_o
  );

  // 5510 is checked on a second write with the same key and another addr_i[15:4]
  cov_5510_same_key_other_upper_addr: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_hit_a_q && fv_seen_a && !fv_tick4096_due && $past(dir_i)
      && fv_addr_q[15:4] != fv_ref_addr_a[15:4]
  );

  // 5511 is checked on a second write with the same key and other unused wdata bits
  cov_5511_same_key_other_unused_wdata: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_hit_d_q && fv_seen_d && !fv_tick4096_due && $past(dir_i)
      && fv_wdata_q != fv_ref_wdata_d
  );

  // The main core is started by SYS_CTRL[0] (5601, T3)
  cov_5601_mc_start: cover property(
    @(posedge clk) disable iff (!rst_n)
      $past(fv_wr_sys && wdata_i[0] && !mc_run_o) && mc_run_o
  );

  // A SYS_CTRL write with run and halt set while running (5602, S-2)
  cov_5602_run_and_halt_write: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_wr_sys && wdata_i[0] && wdata_i[1] && mc_run_o
  );

  // A HALT instruction in the clock of a SYS_CTRL run write (5603, D-SYS-8)
  cov_5603_halt_with_run_write: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_wr_sys && wdata_i[0] && mc_halt_i
  );

  // A restart-only SYS_CTRL write while running keeps the core running (5604)
  cov_5604_restart_keeps_running: cover property(
    @(posedge clk) disable iff (!rst_n)
      $past(fv_wr_sys && wdata_i[2:0] == 3'b100 && mc_run_o) && mc_run_o
  );

  // RUN_MASK = 0x0003 starts SC0 and SC1 together (5605, T2)
  cov_5605_run_mask_0003: cover property(
    @(posedge clk) disable iff (!rst_n)
      $past(fv_wr_rm && wdata_i[7:0] == 8'h03) && sc_run_o == 4'b0011
  );

  // Run and halt for the same sub-core in one write: halt only (5606, S-2)
  cov_5606_run_and_halt_same_n: cover property(
    @(posedge clk) disable iff (!rst_n)
      $past(fv_wr_rm && wdata_i[0] && wdata_i[4]) && sc_halt_o[0]
  );

  // A restart in the middle of a /16 period (5701, T1)
  cov_5701_restart_mid_period: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_restart && fv_tick_c[3:0] == 4'd7
  );

  // IRQ set and clear in the same clock: IRQ stays set (5801, S-4c, T4)
  cov_5801_set_wins: cover property(
    @(posedge clk) disable iff (!rst_n)
      $past(mc_irq_i && fv_wr_irq && wdata_i[0]) && irq_o
  );

  // IRQ cleared by a write of 1 (5802, T4)
  cov_5802_irq_cleared: cover property(
    @(posedge clk) disable iff (!rst_n)
      $past(fv_wr_irq && wdata_i[0] && irq_o) && !irq_o
  );

  // An IRQ write of 0 while IRQ is set (5803)
  cov_5803_irq_write_zero: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_wr_irq && !wdata_i[0] && irq_o
  );

  // The doorbell is rung and then cleared (5804, R-3)
  cov_5804_doorbell_cleared: cover property(
    @(posedge clk) disable iff (!rst_n)
      $past(fv_wr_db && !wdata_i[0] && wait_o[12]) && !wait_o[12]
  );

  // WAIT bit 14 with an error only, no sub-core halted (5805, T8)
  cov_5805_bit14_error_only: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rst_released && sc_halted_i == 4'd0 && sc_err_i != 4'd0 && wait_o[14]
  );

endmodule

// fv_pin_layer_e2e: properties of pin_layer that use more than one interface: the
// bus window (read data, read-back, IN read), the pad outputs on the TT pins (reset
// values, source select, modes, write timing) and the input chain (pad and loopback
// paths, glitch filter, write timing). Reference logic is built from the ports and
// the spec tables and timing only (no Impl spec §4 equations).
// Testplan: ../testplan/pin_layer_fv_testplan.md
// Note: yosys-slang takes boolean properties only, so "a |-> b" is written
// "a -> b" and "a |=> b" is written "$past(a) -> b".
//
// Clocks: a write or read accepted in clock W has its effects from W+1. A property
// clocked on posedge clk sees the values of the clock that this edge ends.

module fv_pin_layer_e2e (
  input logic        clk,
  input logic        rst_n,
  input logic        req_i,
  input logic        dir_i,
  input logic [4:0]  addr_i,
  input logic [15:0] wdata_i,
  input logic [15:0] rdata_o,
  input logic [7:0]  ui_in,
  input logic [7:0]  uio_in,
  input logic        miso_i,
  input logic [7:1]  uo_out,
  input logic [7:0]  uio_out,
  input logic [7:0]  uio_oe,
  input logic [23:0] sc_q_i,
  input logic [23:0] sc_qoe_i,
  input logic [7:0]  tap0_i,
  input logic        tap0_oe_i,
  input logic [7:0]  tap2_i,
  input logic        tap2_oe_i,
  input logic        irq_i,
  input logic [15:0] in_o
);

  // ---------------------------------------------------------------------------
  // Helper logic: bus accesses and offsets (Impl spec §3 bus window)
  // ---------------------------------------------------------------------------

  // Write / read accepted this clock: ready is tied 1 (4101, 4102), so every
  // request is accepted in its own clock W
  logic fv_wr, fv_rd;
  assign fv_wr = rst_n && req_i && dir_i;
  assign fv_rd = rst_n && req_i && !dir_i;

  // Offset classes: 0x00-0x0E PAD_CFG[p], 0x10 GPIO_OUT, 0x11 GPIO_OE, 0x12 IN,
  // 0x13 FILT_UI, 0x14 FILT_UIO, 0x15 LOOPBACK, 0x0F and 0x16-0x1F unused
  logic fv_a_cfg, fv_a_gout, fv_a_goe, fv_a_in, fv_a_fui, fv_a_fuio, fv_a_lb, fv_a_unused;
  assign fv_a_cfg    = addr_i <= 5'h0E;
  assign fv_a_gout   = addr_i == 5'h10;
  assign fv_a_goe    = addr_i == 5'h11;
  assign fv_a_in     = addr_i == 5'h12;
  assign fv_a_fui    = addr_i == 5'h13;
  assign fv_a_fuio   = addr_i == 5'h14;
  assign fv_a_lb     = addr_i == 5'h15;
  assign fv_a_unused = addr_i == 5'h0F || addr_i >= 5'h16;

  // Set once reset has been released (initialized, so a cover cannot be hit by the
  // arbitrary start values of the first clock)
  logic fv_rst_released = 1'b0;
  always_ff @(posedge clk) if (rst_n) fv_rst_released <= 1'b1;

  // Clocks since rst_n was last sampled low (saturates at 7; initialized)
  logic [2:0] fv_out_of_rst = 3'd0;
  always_ff @(posedge clk)
    if (!rst_n) fv_out_of_rst <= 3'd0;
    else if (fv_out_of_rst < 3'd7) fv_out_of_rst <= fv_out_of_rst + 3'd1;

  // ---------------------------------------------------------------------------
  // Helper logic: symbolic pad p and input k
  // ---------------------------------------------------------------------------

  // Symbolic indices: any value, chosen at the start and then constant (no reset,
  // holds itself; read_slang ignores (* anyconst *)). fv_p: pad under check, 0-6 =
  // uo1-uo7 (uo_out[p+1]), 7-14 = uio0-uio7 (uio_out / uio_oe[p-7]), 15 checks
  // nothing; fv_k: input under check, 0-7 = ui0-ui7, 8-15 = uio0-uio7
  logic [3:0] fv_p, fv_k;
  always_ff @(posedge clk) begin
    fv_p <= fv_p;
    fv_k <= fv_k;
  end

  logic fv_p_ok, fv_p_uo;
  assign fv_p_ok = fv_p <= 4'd14;
  assign fv_p_uo = fv_p <= 4'd6;

  // ---------------------------------------------------------------------------
  // Helper logic: register shadows (applied writes; reset values Impl spec §4.0)
  // ---------------------------------------------------------------------------

  // Writes that act on pad p: PAD_CFG[p], GPIO_OUT, GPIO_OE
  logic fv_wr_cfg_p, fv_pad_wr;
  assign fv_wr_cfg_p = fv_wr && fv_a_cfg && addr_i[3:0] == fv_p;
  assign fv_pad_wr   = fv_wr_cfg_p || (fv_wr && (fv_a_gout || fv_a_goe));

  // FILT and LOOPBACK of input k as written: FILT_UI input k at [2k+1:2k],
  // FILT_UIO input 8 + k at [2k+1:2k], LOOPBACK bit k (Impl spec §3 bus window, D-PL-7)
  logic       fv_wr_filt_k, fv_wr_lb_k;
  logic [1:0] fv_wdata_filt_k;
  assign fv_wr_filt_k    = fv_wr && (fv_k[3] ? fv_a_fuio : fv_a_fui);
  assign fv_wdata_filt_k = wdata_i[{fv_k[2:0], 1'b0} +: 2];
  assign fv_wr_lb_k      = fv_wr && fv_a_lb;

  // Shadows: PAD_CFG[p] (SRC [5:0], MODE [7:6]) and whether it has been written since
  // reset, GPIO_OUT / GPIO_OE [14:0], FILT and LOOPBACK of input k. A write in W
  // updates them at the edge ending W, so they hold the new value from W+1.
  logic [7:0]  fv_cfg_p;
  logic        fv_cfg_seen_p;
  logic [14:0] fv_gout, fv_goe;
  logic [1:0]  fv_filt_k;
  logic        fv_lb_k;
  always_ff @(posedge clk)
    if (!rst_n) begin
      fv_cfg_p      <= 8'd0;               // SRC 0 (none), MODE 0
      fv_cfg_seen_p <= 1'b0;
      fv_gout       <= 15'd0;
      fv_goe        <= 15'd0;
      fv_filt_k     <= 2'd0;
      fv_lb_k       <= 1'b0;
    end else begin
      if (fv_wr_cfg_p) begin
        fv_cfg_p      <= wdata_i[7:0];
        fv_cfg_seen_p <= 1'b1;
      end
      if (fv_wr && fv_a_gout) fv_gout   <= wdata_i[14:0];
      if (fv_wr && fv_a_goe)  fv_goe    <= wdata_i[14:0];
      if (fv_wr_filt_k)       fv_filt_k <= fv_wdata_filt_k;
      if (fv_wr_lb_k)         fv_lb_k   <= wdata_i[fv_k];
    end

  logic [5:0] fv_src;
  logic [1:0] fv_mode;
  assign fv_src  = fv_cfg_p[5:0];
  assign fv_mode = fv_cfg_p[7:6];

  // ---------------------------------------------------------------------------
  // Helper logic: pad p reference (Architecture §6.3 source codes, PL-03, PL-04 table)
  // ---------------------------------------------------------------------------

  // Selected value v and drive enable e of pad p in this clock: SRC 0 none; 1 GPIO;
  // 2 IRQ (enable 1); 8 + 6n + k sub-core n output Ok; 32-39 SC0 taps; 40-47 SC2
  // taps; 3-7 and 48-63 none
  logic fv_v, fv_e;
  always_comb begin
    fv_v = 1'b0;
    fv_e = 1'b0;
    if (fv_src == 6'd1) begin
      fv_v = fv_gout[fv_p];
      fv_e = fv_goe[fv_p];
    end else if (fv_src == 6'd2) begin
      fv_v = irq_i;
      fv_e = 1'b1;
    end else if (fv_src >= 6'd8 && fv_src <= 6'd31) begin
      fv_v = sc_q_i[fv_src - 6'd8];
      fv_e = sc_qoe_i[fv_src - 6'd8];
    end else if (fv_src >= 6'd32 && fv_src <= 6'd39) begin
      fv_v = tap0_i[fv_src[2:0]];
      fv_e = tap0_oe_i;
    end else if (fv_src >= 6'd40 && fv_src <= 6'd47) begin
      fv_v = tap2_i[fv_src[2:0]];
      fv_e = tap2_oe_i;
    end
  end

  // Expected pad drive by mode (PL-04 table): uo pads show v in push-pull and
  // open-drain (no output enable, D-PL-8), 0 as inputs; uio pads: push-pull out = v,
  // oe = e; open-drain out = 0, drives (pulls low) only while e = 1 and v = 0;
  // input (MODE 2, 3) out = 0, oe = 0
  logic fv_exp_out, fv_exp_oe;
  always_comb begin
    fv_exp_out = 1'b0;
    fv_exp_oe  = 1'b0;
    if (fv_p_uo) begin
      if (!fv_mode[1]) fv_exp_out = fv_v;
    end else if (fv_mode == 2'd0) begin
      fv_exp_out = fv_v;
      fv_exp_oe  = fv_e;
    end else if (fv_mode == 2'd1) begin
      fv_exp_oe  = fv_e && !fv_v;
    end
  end

  // Pad p as seen on the TT pins (uo pads have no output enable)
  logic fv_pad_out, fv_pad_oe;
  assign fv_pad_out = fv_p_uo ? uo_out[fv_p + 4'd1] : uio_out[fv_p - 4'd7];
  assign fv_pad_oe  = fv_p_uo ? 1'b0 : uio_oe[fv_p - 4'd7];

  // Every output source, for 4605
  logic [66:0] fv_srcs;
  assign fv_srcs = {irq_i, sc_q_i, sc_qoe_i, tap0_i, tap0_oe_i, tap2_i, tap2_oe_i};

  // ---------------------------------------------------------------------------
  // Helper logic: read scoreboard (Impl spec §3 bus window, D-PL-2, P-6)
  // ---------------------------------------------------------------------------

  // Expected read data of an access in this clock: GPIO_OUT / GPIO_OE in [14:0]
  // (bit 15 reads 0), IN as it is in W, 0 for every other offset
  logic [15:0] fv_exp_rdata;
  always_comb begin
    fv_exp_rdata = 16'd0;
    if (fv_a_gout)     fv_exp_rdata = {1'b0, fv_gout};
    else if (fv_a_goe) fv_exp_rdata = {1'b0, fv_goe};
    else if (fv_a_in)  fv_exp_rdata = in_o;
  end

  // Read accepted in the previous clock (W), its offset and expected data
  // (fv_rd_q initialized: no read before the first clock)
  logic        fv_rd_q = 1'b0;
  logic [4:0]  fv_rd_addr_q;
  logic [15:0] fv_exp_rdata_q;
  always_ff @(posedge clk) begin
    fv_rd_q        <= fv_rd;
    fv_rd_addr_q   <= addr_i;
    fv_exp_rdata_q <= fv_exp_rdata;
  end

  // Write to an unused offset or to IN (changes nothing, 4605)
  logic fv_nop_wr;
  assign fv_nop_wr = fv_wr && (fv_a_unused || fv_a_in);

  // ---------------------------------------------------------------------------
  // Helper logic: input k sample history (PL-08 to PL-12, Impl spec §3, §6 T1-T3)
  // ---------------------------------------------------------------------------

  // Pad level of input k, and its loopback value: k = 0 MISO; 1-7 uo_out[k] (after
  // MODE); 8-15 uio_out[k-8] while driven, 1 when released (pull-up) (PL-11, P-5)
  logic fv_pad_k, fv_lbv_k;
  assign fv_pad_k = fv_k[3] ? uio_in[fv_k[2:0]] : ui_in[fv_k[2:0]];
  always_comb begin
    if (fv_k == 4'd0)  fv_lbv_k = miso_i;
    else if (!fv_k[3]) fv_lbv_k = uo_out[fv_k[2:0]];
    else               fv_lbv_k = uio_oe[fv_k[2:0]] ? uio_out[fv_k[2:0]] : 1'b1;
  end

  // Source of input k under the setting of this clock: a LOOPBACK write in W is used
  // from the sample at the edge ending W+1 (Impl spec §2, 4805)
  logic fv_in_src_k;
  assign fv_in_src_k = fv_lb_k ? fv_lbv_k : fv_pad_k;

  // fv_h[j] = source of input k sampled at the rising edge j clocks before the one
  // that started this clock (fv_h[0]: the edge that started it). A level sampled at
  // edge E is on in_o from the clock after edge E + 1 (f = 0), so in this clock
  // in_o[k] = fv_h[1] with f = 0. fv_h_vld counts the filled entries (initialized).
  logic [4:0] fv_h;
  logic [2:0] fv_h_vld = 3'd0;
  always_ff @(posedge clk) begin
    fv_h <= {fv_h[3:0], fv_in_src_k};
    if (fv_h_vld < 3'd7) fv_h_vld <= fv_h_vld + 3'd1;
  end

  // f + 1 consecutive samples fv_h[1] .. fv_h[1+f] all 1 / all 0
  logic fv_run1, fv_run0;
  always_comb
    case (fv_filt_k)
      2'd0:    begin fv_run1 = fv_h[1];    fv_run0 = !fv_h[1];    end
      2'd1:    begin fv_run1 = &fv_h[2:1]; fv_run0 = ~|fv_h[2:1]; end
      2'd2:    begin fv_run1 = &fv_h[3:1]; fv_run0 = ~|fv_h[3:1]; end
      default: begin fv_run1 = &fv_h[4:1]; fv_run0 = ~|fv_h[4:1]; end
    endcase

  // Clocks since FILT / LOOPBACK of input k last changed (0 in the first clock with
  // the new value; saturates at 7; initialized). A reset that clears a non-zero
  // setting counts as a change: it clears the latches asynchronously, possibly before
  // the edge at which the shadows clear.
  logic       fv_filt_chg, fv_lb_chg;
  logic [2:0] fv_filt_age = 3'd0;
  logic [2:0] fv_lb_age   = 3'd0;
  assign fv_filt_chg = (!rst_n && fv_filt_k != 2'd0) || (fv_wr_filt_k && fv_wdata_filt_k != fv_filt_k);
  assign fv_lb_chg   = (!rst_n && fv_lb_k) || (fv_wr_lb_k && wdata_i[fv_k] != fv_lb_k);
  always_ff @(posedge clk) begin
    if (fv_filt_chg) fv_filt_age <= 3'd0;
    else if (fv_filt_age < 3'd7) fv_filt_age <= fv_filt_age + 3'd1;
    if (fv_lb_chg) fv_lb_age <= 3'd0;
    else if (fv_lb_age < 3'd7) fv_lb_age <= fv_lb_age + 3'd1;
  end

  // Settings of input k settled for the check of this clock:
  // - 4801: the setting of this clock was also used at the edge that loaded in_o and
  //   for the sample it shows (2 clocks);
  // - 4802-4804: unchanged over the f + 1 samples and the edge that loaded in_o, with
  //   margin (6 clocks, P-4: a change while the input moves can add or drop one transition)
  logic fv_set_2, fv_set_6;
  assign fv_set_2 = fv_filt_age >= 3'd2 && fv_lb_age >= 3'd2 && fv_h_vld >= 3'd2;
  assign fv_set_6 = fv_filt_age >= 3'd6 && fv_lb_age >= 3'd6 && fv_h_vld >= 3'd5;

  // ---------------------------------------------------------------------------
  // rdata_o (bus read data)
  // ---------------------------------------------------------------------------

  // In the clock after an accepted read, rdata_o is that read's data (Impl spec §3 port
  // timing, Sysbus spec bus protocol, BUS-02, D-BUS-9). Mirrors 2404 of fv_sysbus.
  ast_4104_rdata_in_w1: assert property(
    @(posedge clk) disable iff (!rst_n)
      fv_rd_q -> (rdata_o == fv_exp_rdata_q)
  );

  // A GPIO_OUT read (0x10) returns wdata_i[14:0] of the last accepted GPIO_OUT write
  // (0 after reset) in bits 14:0, and 0 in bit 15 (Impl spec §3 bus window, D-PL-6, P-6,
  // PL-15, Impl spec §6 T4)
  ast_4601_gpio_out_readback: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_q && fv_rd_addr_q == 5'h10) -> (rdata_o == {1'b0, $past(fv_gout)})
  );

  // A GPIO_OE read (0x11) returns wdata_i[14:0] of the last accepted GPIO_OE write
  // (0 after reset) in bits 14:0, and 0 in bit 15 (Impl spec §3 bus window, D-PL-6, P-6, PL-15)
  ast_4602_gpio_oe_readback: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_q && fv_rd_addr_q == 5'h11) -> (rdata_o == {1'b0, $past(fv_goe)})
  );

  // An IN read (0x12) returns in_o as it was in the accept clock W (Impl spec §3 bus
  // window, D-PL-2, P-6, Impl spec §6 T4)
  ast_4603_in_read_clock_w: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_q && fv_rd_addr_q == 5'h12) -> (rdata_o == $past(in_o))
  );

  // A read of a write-only offset (0x00-0x0E, 0x13-0x15) or an unused offset (0x0F,
  // 0x16-0x1F) returns 0 (PL-15, D-PL-6, Impl spec §3 bus window)
  ast_4604_wo_unused_read_zero: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_q && (fv_rd_addr_q <= 5'h0E || (fv_rd_addr_q >= 5'h13 && fv_rd_addr_q <= 5'h15) ||
                   fv_rd_addr_q == 5'h0F || fv_rd_addr_q >= 5'h16)) -> (rdata_o == 16'd0)
  );

  // A write to an unused offset (0x0F, 0x16-0x1F) or to IN (0x12) changes no register
  // (PL-15, Impl spec §3 bus window, IN access R). Checked on the pad outputs: with every
  // source unchanged, they are the same in W+1 as in W. Later reads and in_o are covered
  // by 4601, 4602 and 4801-4804, whose shadows ignore these writes.
  ast_4605_nop_write_no_effect: assert property(
    @(posedge clk) disable iff (!rst_n)
      ($past(fv_nop_wr) && $stable(fv_srcs)) -> $stable({uo_out, uio_out, uio_oe})
  );

  // ---------------------------------------------------------------------------
  // uo_out, uio_out, uio_oe (TT pins)
  // ---------------------------------------------------------------------------

  // uo_out[p + 1] = 0 (p = 0-6) from reset until the clock after the first accepted
  // PAD_CFG[p] write (G-02, VER-06, Impl spec §4.0, §7, Architecture §6.5)
  ast_4201_uo_zero_until_cfg: assert property(
    @(posedge clk)
      (fv_p_ok && fv_p_uo && (!rst_n || !fv_cfg_seen_p)) -> !fv_pad_out
  );

  // uio_out[p - 7] = 0 (p = 7-14) from reset until the clock after the first accepted
  // PAD_CFG[p] write (G-02, VER-06, Impl spec §4.0, §7)
  ast_4202_uio_out_zero_until_cfg: assert property(
    @(posedge clk)
      (fv_p_ok && !fv_p_uo && (!rst_n || !fv_cfg_seen_p)) -> !fv_pad_out
  );

  // uio_oe[p - 7] = 0 (p = 7-14) from reset until the clock after the first accepted
  // PAD_CFG[p] write (G-02, VER-06, Impl spec §4.0, §7)
  ast_4203_uio_oe_zero_until_cfg: assert property(
    @(posedge clk)
      (fv_p_ok && !fv_p_uo && (!rst_n || !fv_cfg_seen_p)) -> !fv_pad_oe
  );

  // Pad value integrity: with MODE = 0, pad p shows SRC 0 -> 0; 1 -> GPIO_OUT[p];
  // 2 -> irq_i; 3-7 -> 0; 8 + 6n + k -> sc_q_i[6n + k]; 32 + j -> tap0_i[j]; 40 + j ->
  // tap2_i[j]; 48-63 -> 0, in the same clock as its source. Checked on uo_out and
  // uio_out (symbolic pad p) (PL-01, PL-03, PL-05, PL-06, Architecture §6.3, Impl spec §3, §6 T1)
  ast_4701_pad_value_select: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_p_ok && fv_mode == 2'd0) -> (fv_pad_out == fv_v)
  );

  // Drive-enable integrity: with MODE = 0, uio pad p has drive enable SRC 0 -> 0;
  // 1 -> GPIO_OE[p]; 2 -> 1; 3-7 -> 0; 8 + 6n + k -> sc_qoe_i[6n + k]; 32-39 -> tap0_oe_i;
  // 40-47 -> tap2_oe_i; 48-63 -> 0, in the same clock as its source (PL-03, PL-04, PL-05,
  // Architecture §6.3, Impl spec §6 T5)
  ast_4702_pad_oe_select: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_p_ok && !fv_p_uo && fv_mode == 2'd0) -> (fv_pad_oe == fv_e)
  );

  // uio pad modes: with MODE = 1 (open-drain) uio_out = 0 and uio_oe = e AND NOT v;
  // with MODE = 2 or 3 (input) uio_out = 0 and uio_oe = 0 (PL-04, Impl spec §6 T5,
  // Architecture §3). Checked on uio_out and uio_oe.
  ast_4703_uio_modes: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_p_ok && !fv_p_uo && fv_mode != 2'd0) ->
        (!fv_pad_out && fv_pad_oe == (fv_mode == 2'd1 && fv_e && !fv_v))
  );

  // uo pad modes: with MODE = 1 (open-drain) a uo pad shows the selected value as with
  // MODE = 0; with MODE = 2 or 3 (input) it shows 0 (PL-04, D-PL-8, P-2, Architecture §3)
  ast_4704_uo_modes: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_p_ok && fv_p_uo && fv_mode != 2'd0) -> (fv_pad_out == (fv_mode == 2'd1 && fv_v))
  );

  // A PAD_CFG[p], GPIO_OUT or GPIO_OE write accepted in W acts on the pad outputs from
  // W+1, and not in W: in W the pad follows the old settings, in W+1 the new ones
  // (PL-07, D-PL-6, Impl spec §2, §3 bus window, §6 T3, T4, Requirements §12).
  // Checked on uo_out, uio_out and uio_oe.
  ast_4705_pad_write_from_w1: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_p_ok && (fv_pad_wr || $past(fv_pad_wr))) ->
        (fv_pad_out == fv_exp_out && fv_pad_oe == fv_exp_oe)
  );

  // ---------------------------------------------------------------------------
  // in_o (input chain)
  // ---------------------------------------------------------------------------

  // Pad path integrity: with FILT and LOOPBACK of input k at 0, the level of pad k
  // (ui_in[k] / uio_in[k - 8], whatever uio_oe is) sampled at edge E is on in_o[k] from
  // the clock after edge E + 1 (PL-08, PL-09, PL-12, D-PL-1, Impl spec §3, §6 T1,
  // Requirements §12, G-04). Also during reset: the chain has no reset.
  ast_4801_pad_path_latency: assert property(
    @(posedge clk)
      (fv_set_2 && fv_filt_k == 2'd0 && !fv_lb_k) -> (in_o[fv_k] == fv_h[1])
  );

  // With FILT of input k = f (1-3), a new pad level sampled at f + 1 consecutive edges
  // E .. E + f is on in_o[k] from the clock after edge E + 1 + f, exactly f clocks later
  // than with f = 0 (PL-10, D-PL-5, D-PL-7, P-3, Impl spec §5 filter states, §6 T2).
  // Checked only while FILT and LOOPBACK of input k are unchanged (P-4).
  ast_4802_filter_passes_level: assert property(
    @(posedge clk)
      (fv_set_6 && fv_filt_k != 2'd0 && !fv_lb_k) ->
        ((fv_run1 -> in_o[fv_k]) && (fv_run0 -> !in_o[fv_k]))
  );

  // With FILT of input k = f (1-3), a pad level sampled at f or fewer consecutive edges
  // never reaches in_o[k]: in_o[k] moves to a level only after f + 1 samples of it
  // (PL-10, D-PL-5, P-3, Impl spec §5 filter states, §6 T2).
  // Checked only while FILT and LOOPBACK of input k are unchanged (P-4).
  ast_4803_filter_drops_glitch: assert property(
    @(posedge clk)
      (fv_set_6 && fv_filt_k != 2'd0 && !fv_lb_k && in_o[fv_k] != $past(in_o[fv_k])) ->
        (in_o[fv_k] ? fv_run1 : fv_run0)
  );

  // Loopback integrity: with LOOPBACK bit k = 1, input k takes the output side of its pad
  // instead of the pad, with the latency of 4801 (FILT of input k = 0): k = 0 <- miso_i;
  // 1-7 <- uo_out[k]; 8-15 <- uio_out[k - 8] when uio_oe[k - 8] = 1, else 1 (PL-11, O-08,
  // P-5, Impl spec §6 T3). Checked only while FILT and LOOPBACK of input k are unchanged (P-4).
  ast_4804_loopback_path: assert property(
    @(posedge clk)
      (fv_set_6 && fv_filt_k == 2'd0 && fv_lb_k) -> (in_o[fv_k] == fv_h[1])
  );

  // A LOOPBACK write accepted in W applies from W+1: the sample at the edge ending W
  // still takes the old source, the one at the edge ending W+1 the new one; with
  // FILT = 0 they are on in_o in W+2 and W+3 (Impl spec §2, §3 bus window, PL-07,
  // Requirements §12). The FILT part of the row is not observable without P-4 (a
  // FILT change shows only while the input moves); it has a cover only.
  ast_4805_lb_write_from_w1: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_lb_age == 3'd2 && fv_out_of_rst >= 3'd4 && fv_filt_k == 2'd0 &&
       fv_filt_age >= 3'd3 && fv_h_vld >= 3'd3) ->
        (in_o[fv_k] == fv_h[1] && $past(in_o[fv_k]) == $past(fv_h[1]))
  );

  // ---------------------------------------------------------------------------
  // Covers
  // ---------------------------------------------------------------------------

  // GPIO_OUT reads back a non-zero value (4601, T4)
  cov_4601_gpio_out_read: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rd_q && fv_rd_addr_q == 5'h10 && rdata_o != 16'd0
  );

  // GPIO_OE reads back a non-zero value (4602)
  cov_4602_gpio_oe_read: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rd_q && fv_rd_addr_q == 5'h11 && rdata_o != 16'd0
  );

  // An IN read returns a non-zero value (4603, T4)
  cov_4603_in_read: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rd_q && fv_rd_addr_q == 5'h12 && rdata_o != 16'd0
  );

  // A write-only offset is read after it was written (4604)
  cov_4604_cfg_read_after_write: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_p_ok && fv_cfg_seen_p && fv_rd_q && fv_rd_addr_q == {1'b0, fv_p}
  );

  // A write to an unused offset (4605)
  cov_4605_unused_write: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_nop_wr && fv_a_unused
  );

  // A write to IN (4605)
  cov_4605_in_write: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_nop_wr && fv_a_in
  );

  // A uo pad goes high in the clock after its first PAD_CFG write (4201)
  cov_4201_uo_first_cfg: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_p_ok && fv_p_uo && $past(fv_wr_cfg_p && !fv_cfg_seen_p) && fv_pad_out
  );

  // A uio pad drives in the clock after its first PAD_CFG write (4203)
  cov_4203_uio_first_cfg: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_p_ok && !fv_p_uo && $past(fv_wr_cfg_p && !fv_cfg_seen_p) && fv_pad_oe
  );

  // Reset is applied while pad p is configured (4201-4203, G-02)
  cov_4203_reset_while_cfg: cover property(
    @(posedge clk)
      !rst_n && fv_rst_released && $past(rst_n && fv_cfg_seen_p && fv_p_ok)
  );

  // Pad p shows GPIO_OUT = 1 (4701, SRC 1)
  cov_4701_src_gpio: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_p_ok && fv_mode == 2'd0 && fv_src == 6'd1 && fv_pad_out
  );

  // Pad p shows the IRQ (4701, SRC 2)
  cov_4701_src_irq: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_p_ok && fv_mode == 2'd0 && fv_src == 6'd2 && fv_pad_out
  );

  // Pad p shows a sub-core output (4701, SRC 8-31)
  cov_4701_src_sc: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_p_ok && fv_mode == 2'd0 && fv_src >= 6'd8 && fv_src <= 6'd31 && fv_pad_out
  );

  // Pad p shows an SC0 tap (4701, SRC 32-39)
  cov_4701_src_tap0: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_p_ok && fv_mode == 2'd0 && fv_src >= 6'd32 && fv_src <= 6'd39 && fv_pad_out
  );

  // Pad p shows an SC2 tap (4701, SRC 40-47)
  cov_4701_src_tap2: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_p_ok && fv_mode == 2'd0 && fv_src >= 6'd40 && fv_src <= 6'd47 && fv_pad_out
  );

  // A uio pad is driven by a sub-core drive enable (4702)
  cov_4702_oe_sc: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_p_ok && !fv_p_uo && fv_mode == 2'd0 && fv_src >= 6'd8 && fv_src <= 6'd31 && fv_pad_oe
  );

  // An open-drain uio pad pulls low (4703, T5)
  cov_4703_open_drain_low: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_p_ok && !fv_p_uo && fv_mode == 2'd1 && fv_pad_oe
  );

  // A uo pad in input mode with a selected value of 1 (4704)
  cov_4704_uo_input_mode: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_p_ok && fv_p_uo && fv_mode[1] && fv_v
  );

  // A pad write changes the pad in W+1 (4705, T3, T4)
  cov_4705_write_changes_pad: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_p_ok && $past(fv_pad_wr) && fv_pad_out != $past(fv_pad_out)
  );

  // A pad change reaches in_o with f = 0 (4801, T1)
  cov_4801_pad_reaches_in: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_set_2 && fv_filt_k == 2'd0 && !fv_lb_k && in_o[fv_k] != $past(in_o[fv_k])
  );

  // A level passes the filter with f = 3 (4802)
  cov_4802_f3_level_passes: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_set_6 && fv_filt_k == 2'd3 && !fv_lb_k && in_o[fv_k] != $past(in_o[fv_k])
  );

  // A 3-sample glitch is dropped with f = 3 (4803, T2)
  cov_4803_f3_glitch_dropped: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_set_6 && fv_filt_k == 2'd3 && !fv_lb_k && fv_h[1] == in_o[fv_k] &&
      fv_h[2] != in_o[fv_k] && fv_h[3] != in_o[fv_k] && fv_h[4] != in_o[fv_k]
  );

  // A loopback value change reaches in_o (4804, T3)
  cov_4804_loopback_change: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_set_6 && fv_filt_k == 2'd0 && fv_lb_k && in_o[fv_k] != $past(in_o[fv_k])
  );

  // A LOOPBACK write with old and new sources different at the switch (4805)
  cov_4805_lb_write: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_lb_age == 3'd2 && fv_out_of_rst >= 3'd4 && fv_filt_k == 2'd0 &&
      fv_filt_age >= 3'd3 && fv_h_vld >= 3'd3 && fv_h[1] != fv_h[2]
  );

  // A FILT write changes the filter of input k (4805, FILT part: cover only)
  cov_4805_filt_write: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rst_released && fv_filt_age == 3'd0 && fv_filt_k != 2'd0
  );

endmodule

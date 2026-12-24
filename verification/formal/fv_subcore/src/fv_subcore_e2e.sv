// fv_subcore_e2e: properties of subcore across its ports: the programming rules on
// accepted writes, the bus window and read data (W+1), run control, the sequencer,
// the datapath (FIFOs, events, timers, counter, SA, SB) and the output stage, with
// the latency contracts. Internal behaviour is predicted by a reference model built
// from the specs (helper logic below) and compared at reads and at the outputs.
// Testplan: ../testplan/subcore_fv_testplan.md
// Note: yosys-slang takes boolean properties only, so "a |-> b" is written
// "a -> b" and "a |-> ##2 b" is written "$past(a, 2) -> b".

module fv_subcore_e2e
  import fv_subcore_pkg::*;
#(
  parameter IS_MASTER = 0
) (
  input logic        clk,
  input logic        rst_n,
  input logic        req_i,
  input logic        dir_i,
  input logic [6:0]  addr_i,
  input logic [15:0] wdata_i,
  input logic        wready_o,
  input logic        rready_o,
  input logic [15:0] rdata_o,
  input logic [15:0] in_i,
  input logic [15:0] in_r_i,
  input logic [5:0]  q_o,
  input logic [5:0]  qoe_o,
  input logic [7:0]  tap_o,
  input logic        tap_oe_o,
  input logic        run_i,
  input logic        halt_i,
  input logic [2:0]  tick_i,
  input logic        fa_space_o,
  input logic        fb_ne_o,
  input logic        ntf_o,
  input logic        halted_o,
  input logic        err_o,
  input logic [1:0]  sig_o,
  input logic [7:0]  sig_i,
  input logic [31:0] p_lo_i,
  input logic [31:0] p_hi_i,
  input logic [1:0]  split_o,
  input logic [2:0]  mstate_o,
  input logic        mheff_o,
  input logic [1:0]  m_split_i,
  input logic [2:0]  m_state_i,
  input logic        m_heff_i,
  input logic [31:0] lo_o,
  input logic [31:0] hi_o
);

  // ---------------------------------------------------------------------------
  // Helper logic: model registers
  // ---------------------------------------------------------------------------

  // Shadows: applied configuration and program (Architecture §4.11, SC-PRG-01)
  logic [15:0] fv_cfg  [0:CFG_WORDS-1];
  logic [31:0] fv_prog [0:15];
  logic [3:0]  fv_mb;

  // Run control (Impl spec §5) and sequencer (SC-SEQ-01)
  logic        fv_halted, fv_step_q, fv_bp_hit;
  logic [4:0]  fv_state;
  logic        fv_entry;

  // Event register (SC-EVU-02), sticky bits (SC-EVU-03), sticky EXT (SC-EXT-02)
  logic [3:0]  fv_evr_e;
  logic        fv_evr_t1p, fv_evr_t1c, fv_evr_t2p, fv_evr_t2c, fv_evr_err;
  logic [3:0]  fv_sticky;
  logic        fv_ext_st;

  // Timers (SC-TMR-01; T1 count 17 bits, T2 16 bits, D-SC-6)
  logic [16:0] fv_t1_cnt;
  logic [15:0] fv_t2_cnt;
  logic        fv_t1_run, fv_t2_run, fv_t1_wave, fv_t2_wave;
  logic        fv_t1_ext;         // fraction carry of the current period
  logic [7:0]  fv_t1_acc;

  // Counter (SC-CNT-01)
  logic [15:0] fv_cnt;

  // SA (SC-SA-01), SB (SC-SB-01)
  logic [15:0] fv_sa_sr;
  logic [4:0]  fv_sa_bc;
  logic        fv_sa_valid, fv_sa_armed, fv_sa_skip;
  logic [7:0]  fv_sa_hold;
  logic [15:0] fv_sb_sr;
  logic [4:0]  fv_sb_bc;
  logic        fv_sb_armed, fv_sb_done, fv_sb_last;

  // FIFO A (SC-FA-01, entry 0 = head) and FIFO B (SC-FB-01)
  logic [16:0] fv_fa_mem [0:3];
  logic [2:0]  fv_fa_cnt;
  logic [16:0] fv_fb_mem [0:1];
  logic [1:0]  fv_fb_kind [0:1];
  logic [1:0]  fv_fb_cnt;
  logic [15:0] fv_fbnew;

  // Flags (SC-STS-01..03)
  logic [2:0]  fv_err;            // {FA_OVR, FB_OVR, FA_EMPTY} = STATUS[12:10]
  logic [2:0]  fv_ntf;
  logic [1:0]  fv_sig;

  // Output stage (SC-OUT-01) and taps (SC-OUT-05)
  logic [1:0]  fv_mode [0:5];
  logic [5:0]  fv_v, fv_oe, fv_q, fv_qoe;
  logic [7:0]  fv_tap;
  logic        fv_tap_oe;
  // 1 from the clock after the first accepted CTRL.SOFT_RESET (flop below); until
  // then q, qoe, taps and tap_oe are held at 0 (Impl spec v1.1 §4.13, D-SC-21)
  logic        fv_srst_seen;

  // ---------------------------------------------------------------------------
  // Helper logic: bus access decode
  // ---------------------------------------------------------------------------

  // Accepted write / read and the CTRL bits of this clock (Requirements §10.2, Impl spec §3)
  logic       fv_wr, fv_rd;
  logic [6:0] fv_ctrl;
  logic       fv_c_run, fv_c_halt, fv_c_step, fv_c_srst, fv_c_fla, fv_c_flb, fv_c_clr;
  logic [2:0] fv_ack;
  logic       fv_mb_wr, fv_fa_push, fv_fa_push_tag;
  logic       fv_cfg_wr, fv_prog_wr, fv_prog_lent, fv_cfg_applied, fv_prog_applied;
  logic [5:0] fv_cfg_idx;
  logic [3:0] fv_prog_row;
  logic       fv_partner_m32, fv_halted_eff;

  always_comb begin
    fv_wr      = req_i && dir_i;
    fv_rd      = req_i && !dir_i;
    fv_ctrl    = (fv_wr && addr_i == OFF_CTRL) ? wdata_i[6:0] : 7'd0;
    fv_c_run   = fv_ctrl[0];
    fv_c_halt  = fv_ctrl[1];
    fv_c_step  = fv_ctrl[2];
    fv_c_srst  = fv_ctrl[3];
    fv_c_fla   = fv_ctrl[4];
    fv_c_flb   = fv_ctrl[5];
    fv_c_clr   = fv_ctrl[6];
    fv_ack     = (fv_wr && addr_i == OFF_NTF_ACK) ? wdata_i[2:0] : 3'd0;
    fv_mb_wr   = fv_wr && addr_i == OFF_MAILBOX;
    fv_fa_push = fv_wr && (addr_i == OFF_FA_PUSH || addr_i == OFF_FA_PUSHT);
    fv_fa_push_tag = addr_i[0];

    // 32/0 partner: held halted, run and STEP ignored (D-SC-8, SC-PRG-03)
    fv_partner_m32 = (IS_MASTER == 0) && m_split_i == 2'd2;
    fv_halted_eff  = fv_halted || fv_partner_m32;

    // Configuration and program writes apply only while halted (G-07, SC-WIN-01);
    // a lent partner row also needs the master halted (Architecture §4.10)
    fv_cfg_wr   = fv_wr && addr_i >= OFF_CFG_LO && addr_i <= OFF_CFG_HI;
    fv_cfg_idx  = 6'(addr_i - OFF_CFG_LO);
    fv_prog_wr  = fv_wr && addr_i >= OFF_PROG_LO && addr_i <= OFF_PROG_HI;
    fv_prog_row = addr_i[4:1];
    fv_prog_lent = (IS_MASTER == 0) && fv_prog_wr &&
                   ((m_split_i == 2'd1 && !fv_prog_row[3]) || m_split_i == 2'd2);
    fv_cfg_applied  = fv_cfg_wr && fv_halted_eff;
    fv_prog_applied = fv_prog_wr && fv_halted_eff && (!fv_prog_lent || m_heff_i);
  end

  // ---------------------------------------------------------------------------
  // Helper logic: applied configuration fields
  // ---------------------------------------------------------------------------

  // Fields of the applied configuration words (Architecture §4.11)
  logic [15:0] fv_t1_per, fv_t1_cmp, fv_t1_ctl, fv_t2_per, fv_t2_cmp, fv_t2_ctl;
  logic [7:0]  fv_t1_frac;
  logic [15:0] fv_cnt_pre, fv_cnt_ctl, fv_m_val, fv_m_mask;
  logic [15:0] fv_sa_cfg, fv_sb_cfg, fv_ext_cfg, fv_seq_cfg, fv_disp_cfg, fv_pre0, fv_pre1;
  logic [15:0] fv_evu [0:3];
  logic [15:0] fv_out [0:5];
  logic [15:0] fv_pato [0:5];

  always_comb begin
    fv_t1_per   = fv_cfg[CFG_T1_PER];
    fv_t1_cmp   = fv_cfg[CFG_T1_CMP];
    fv_t1_ctl   = fv_cfg[CFG_T1_CTL];
    fv_t1_frac  = fv_cfg[CFG_T1_FRAC][7:0];
    fv_t2_per   = fv_cfg[CFG_T2_PER];
    fv_t2_cmp   = fv_cfg[CFG_T2_CMP];
    fv_t2_ctl   = fv_cfg[CFG_T2_CTL];
    fv_cnt_pre  = fv_cfg[CFG_CNT_PRE];
    fv_cnt_ctl  = fv_cfg[CFG_CNT_CTL];
    fv_m_val    = fv_cfg[CFG_M_VAL];
    fv_m_mask   = fv_cfg[CFG_M_MASK];
    fv_sa_cfg   = fv_cfg[CFG_SA];
    fv_sb_cfg   = fv_cfg[CFG_SB];
    fv_ext_cfg  = fv_cfg[CFG_EXT];
    fv_seq_cfg  = fv_cfg[CFG_SEQ];
    fv_disp_cfg = fv_cfg[CFG_DISP];
    fv_pre0     = fv_cfg[CFG_PRE0];
    fv_pre1     = fv_cfg[CFG_PRE1];
    for (int k = 0; k < 4; k++) fv_evu[k] = fv_cfg[CFG_EVU0 + k];
    for (int k = 0; k < 6; k++) begin
      fv_out[k]  = fv_cfg[CFG_OUT0 + k];
      fv_pato[k] = fv_cfg[CFG_PATO0 + k];
    end
  end

  // ---------------------------------------------------------------------------
  // Helper logic: FIFO heads, event units, SA lanes
  // ---------------------------------------------------------------------------

  logic        fv_fa_ne;
  logic [15:0] fv_fa_head;
  logic        fv_fa_head_tag;
  logic [15:0] fv_fb_head;
  logic        fv_fb_head_tag;
  logic        fv_rxfull;
  logic [3:0]  fv_e;              // event units, SC-EVU-01
  logic [4:0]  fv_sa_n, fv_sa_l, fv_sb_n, fv_sb_l;
  logic [8:0]  fv_sa_lane;        // lane output values 0-7, lane 8 reads 0
  logic [7:0]  fv_sa_grp;         // lane values from the shift register

  always_comb begin
    fv_fa_ne       = fv_fa_cnt != 3'd0;
    fv_fa_head     = fv_fa_ne ? fv_fa_mem[0][15:0] : 16'd0;
    fv_fa_head_tag = fv_fa_ne && fv_fa_mem[0][16];
    fv_fb_head     = (fv_fb_cnt != 2'd0) ? fv_fb_mem[0][15:0] : 16'd0;
    fv_fb_head_tag = (fv_fb_cnt != 2'd0) && fv_fb_mem[0][16];
    fv_rxfull      = fv_fb_cnt == 2'd2;

    // Event units: cur = IN[PIN], prev = IN_R[PIN]; level/rise/fall/both; qualifier
    for (int k = 0; k < 4; k++) begin
      logic cur, prev, e;
      cur  = in_i[fv_evu[k][3:0]];
      prev = in_r_i[fv_evu[k][3:0]];
      case (fv_evu[k][5:4])
        2'd0: e = cur;
        2'd1: e = cur && !prev;
        2'd2: e = !cur && prev;
        default: e = cur ^ prev;
      endcase
      if (fv_evu[k][7]) e = e && (in_i[fv_evu[k][11:8]] == fv_evu[k][12]);
      fv_e[k] = e;
    end

    // SA lanes (SC-SA-02, Impl spec §4.8, j = 0..8): LSB first lane j = sr[j]; MSB first
    // lane j = sr[N-1-j]; lanes j >= LANES read 0; empty SA shows the underrun value
    // (0, 1, hold; UDF = 3 reads as 1, P-5), hold only for j < LANES. Lane 8 (OE_LANE on
    // LANE = 7) is always >= LANES: 0 while valid, UDF[0] in underrun unless UDF = hold
    fv_sa_n = n_of(fv_sa_cfg);
    fv_sa_l = lanes_of(fv_sa_cfg[6:5]);
    fv_sb_n = n_of(fv_sb_cfg);
    fv_sb_l = lanes_of(fv_sb_cfg[6:5]);
    for (int j = 0; j < 8; j++) begin
      if (5'(j) >= fv_sa_l) fv_sa_grp[j] = 1'b0;
      else if (!fv_sa_cfg[4]) fv_sa_grp[j] = fv_sa_sr[j];
      else                  fv_sa_grp[j] = (j < fv_sa_n) ? fv_sa_sr[4'(fv_sa_n - 5'd1 - 5'(j))] : 1'b0;
      if (fv_sa_valid)                    fv_sa_lane[j] = fv_sa_grp[j];
      else if (fv_sa_cfg[13:12] == 2'd2)  fv_sa_lane[j] = (5'(j) < fv_sa_l) && fv_sa_hold[j];
      else if (fv_sa_cfg[13:12] == 2'd0)  fv_sa_lane[j] = 1'b0;
      else                                fv_sa_lane[j] = 1'b1;
    end
    fv_sa_lane[8] = !fv_sa_valid && fv_sa_cfg[13:12] != 2'd2 && fv_sa_cfg[12];
  end

  // ---------------------------------------------------------------------------
  // Helper logic: sequencer (fetch, conditions, preemption, DISP)
  // ---------------------------------------------------------------------------

  // Instruction, micro-op strobes, pin codes, conditions, next state (SC-SEQ-02/03, SC-PRE, SC-DSP)
  logic        fv_running, fv_fire;
  logic [31:0] fv_instr, fv_uop, fv_cond;
  logic [4:0]  fv_i_cond, fv_i_t, fv_i_f, fv_i_opa, fv_i_opb;
  logic        fv_i_pe;
  logic [2:0]  fv_i_osel, fv_i_pop;
  logic        fv_ext_level, fv_err_any;
  logic        fv_pre_ev0, fv_pre_ev1, fv_hit0, fv_hit1, fv_disp;
  logic [15:0] fv_disp_src;
  logic [4:0]  fv_disp_field, fv_br_next, fv_next, fv_ntt;
  logic        fv_next_entry, fv_cond_true, fv_bp_now;
  logic [3:0]  fv_consume;
  logic        fv_consume_ext;
  logic [17:0] fv_code;
  logic        fv_run_src, fv_halt_src, fv_sbit;
  logic        fv_state_in_range, fv_entry_in_range, fv_bp_in_range;

  // State range for the split in use (Impl spec §8.1 P-4, Architecture §4.10)
  function automatic logic in_range(input logic [4:0] s, input logic [1:0] split);
    if (IS_MASTER != 0) return (split == 2'd0) ? (s < 5'd16) : (split == 2'd1) ? (s < 5'd24) : 1'b1;
    else                return (split == 2'd1) ? (s >= 5'd8 && s < 5'd16) : (s < 5'd16);
  endfunction

  function automatic logic pre_event(input logic [2:0] ev, input logic [3:0] e,
                                     input logic t1p, input logic t2p,
                                     input logic err, input logic ext);
    case (ev)
      3'd4: return t1p;
      3'd5: return t2p;
      3'd6: return err;
      3'd7: return ext;
      default: return e[ev[1:0]];
    endcase
  endfunction

  always_comb begin
    // running: not halted, or a STEP clock (SC-02, Impl spec §5); a 32/0
    // partner never runs (D-SC-8)
    fv_running = !fv_partner_m32 && (!fv_halted || fv_step_q);
    fv_fire    = fv_running && fv_entry;              // SC-ACT-01

    // Fetch (SC-PRG-03): master states 16-23 from p_lo_i, 24-31 from p_hi_i;
    // 24/8 partner reads its upper half whatever state bit 3 is
    if (IS_MASTER != 0)
      fv_instr = fv_state[4] ? (fv_state[3] ? p_hi_i : p_lo_i) : fv_prog[fv_state[3:0]];
    else if (m_split_i == 2'd1)
      fv_instr = fv_prog[{1'b1, fv_state[2:0]}];
    else
      fv_instr = fv_prog[fv_state[3:0]];

    fv_i_cond = fv_instr[31:27];
    fv_i_t    = fv_instr[26:22];
    fv_i_f    = fv_instr[21:17];
    fv_i_pe   = fv_instr[16];
    fv_i_osel = fv_instr[15:13];
    fv_i_pop  = fv_instr[12:10];
    fv_i_opa  = fv_instr[9:5];
    fv_i_opb  = fv_instr[4:0];

    // Micro-op strobes, both active together (SC-ACT-03)
    fv_uop = 32'd0;
    if (fv_fire) begin
      fv_uop[fv_i_opa] = 1'b1;
      fv_uop[fv_i_opb] = 1'b1;
    end
    fv_uop[0] = 1'b0;

    // Pin codes (SC-ACT-02)
    fv_code = 18'd0;
    if (fv_fire) begin
      if (fv_i_osel <= 3'd5)
        fv_code[3*fv_i_osel +: 3] = fv_i_pop;
      else if (fv_i_osel == 3'd6) begin
        for (int k = 0; k < 6; k++) if (5'(k) < fv_sa_l) fv_code[3*k +: 3] = fv_i_pop;
      end else begin
        for (int k = 0; k < 6; k++)
          case (fv_i_pop)
            3'd0: fv_code[3*k +: 3] = 3'd0;
            3'd6: fv_code[3*k +: 3] = 3'd3;
            3'd7: fv_code[3*k +: 3] = 3'd7;
            default: fv_code[3*k +: 3] = fv_pato[k][3*(fv_i_pop - 3'd1) +: 3];
          endcase
      end
    end

    // EXT level (SC-EXT-01): MASK bits E0 E1 E2 E3 T1P T2P MB SIG RXFULL ERR
    fv_err_any   = fv_err != 3'd0;
    fv_ext_level = |(fv_ext_cfg[9:0] & {fv_err_any, fv_rxfull, sig_i[fv_ext_cfg[14:12]],
                                        fv_mb[fv_ext_cfg[11:10]], fv_evr_t2p, fv_evr_t1p, fv_evr_e});

    // Conditions (SC-SEQ-03), registered values only
    fv_sbit = fv_seq_cfg[13] ? fv_sb_last : fv_sa_lane[0];
    for (int k = 0; k < 4; k++) fv_cond[k] = fv_evr_e[k] || (fv_evu[k][6] && fv_sticky[k]);
    fv_cond[4]  = fv_evr_t1p;
    fv_cond[5]  = fv_evr_t1c;
    fv_cond[6]  = fv_evr_t2p;
    fv_cond[7]  = fv_evr_t2c;
    fv_cond[8]  = !fv_sa_valid;
    fv_cond[9]  = fv_sb_done;
    fv_cond[10] = fv_cnt == 16'd0;
    fv_cond[11] = fv_sbit;
    fv_cond[12] = ((fv_sb_sr ^ fv_m_val) & fv_m_mask) == 16'd0;   // SC-MAT-01
    fv_cond[13] = fv_fa_ne;
    fv_cond[14] = fv_fa_ne && fv_fa_head_tag;
    fv_cond[15] = fv_ext_level || (fv_ext_cfg[15] && fv_ext_st);
    fv_cond[31:16] = in_r_i;
    fv_cond_true = fv_cond[fv_i_cond];

    // Preemption (SC-SEQ-02): PRE EV = E0-E3, T1P, T2P, ERR (error event), EXT level
    fv_pre_ev0 = pre_event(fv_pre0[3:1], fv_evr_e, fv_evr_t1p, fv_evr_t2p, fv_evr_err, fv_ext_level);
    fv_pre_ev1 = pre_event(fv_pre1[3:1], fv_evr_e, fv_evr_t1p, fv_evr_t2p, fv_evr_err, fv_ext_level);
    fv_hit0 = fv_running && fv_pre0[0] && (fv_pre0[9] || fv_i_pe) && fv_pre_ev0;
    fv_hit1 = fv_running && fv_pre1[0] && (fv_pre1[9] || fv_i_pe) && fv_pre_ev1;

    // DISP (SC-DSP-01): SRC = SB, FBNEW, FIFO A head data, IN_R; bits above 15 read 0
    fv_disp = fv_uop[U_DISP];
    case (fv_disp_cfg[1:0])
      2'd0: fv_disp_src = fv_sb_sr;
      2'd1: fv_disp_src = fv_fbnew;
      2'd2: fv_disp_src = fv_fa_head;
      default: fv_disp_src = in_r_i;
    endcase
    fv_disp_field = 5'((fv_disp_src >> fv_disp_cfg[5:2]) & (fv_disp_cfg[6] ? 16'h7 : 16'h3));

    fv_br_next = (fv_cond_true ? fv_i_t : fv_i_f) | (fv_disp ? fv_disp_field : 5'd0);
    if (fv_hit0)      begin fv_next = fv_pre0[8:4]; fv_next_entry = 1'b1; end
    else if (fv_hit1) begin fv_next = fv_pre1[8:4]; fv_next_entry = 1'b1; end
    else              begin fv_next = fv_br_next;   fv_next_entry = fv_br_next != fv_state; end

    // Sticky consumption (SC-SEQ-04, D-SC-17): running, no preemption, C[COND] true
    fv_consume     = 4'd0;
    fv_consume_ext = 1'b0;
    if (fv_running && !fv_hit0 && !fv_hit1 && fv_cond_true) begin
      if (fv_i_cond < 5'd4 && fv_evu[fv_i_cond[1:0]][6]) fv_consume[fv_i_cond[1:0]] = 1'b1;
      if (fv_i_cond == 5'd15 && fv_ext_cfg[15])           fv_consume_ext = 1'b1;
    end

    // Breakpoint (O-03): halts on entering BP_STATE
    fv_bp_now = fv_running && fv_seq_cfg[7] && fv_next_entry && fv_next == fv_seq_cfg[12:8];

    // Run and halt sources (D-SC-9: halt beats run across sources, RUN beats HALT
    // within one CTRL write; D-SC-8: a 32/0 partner ignores run, and the 32/0 hold is
    // itself a halt source, so the partner is still halted when it leaves 32/0,
    // Impl spec §4.3 halt_src)
    fv_run_src  = (run_i || fv_c_run) && !fv_partner_m32;
    fv_halt_src = halt_i || (fv_c_halt && !fv_c_run) || fv_uop[U_HALT] || fv_bp_now ||
                  fv_partner_m32;

    // Ranges for 3107 (assumption in fv_subcore_sysbus_if.sv)
    fv_ntt = fv_seq_cfg[12:8];
    if (IS_MASTER != 0) begin
      fv_state_in_range = in_range(fv_next, fv_seq_cfg[6:5]);
      fv_entry_in_range = in_range(fv_seq_cfg[4:0], fv_seq_cfg[6:5]);
      fv_bp_in_range    = in_range(fv_ntt, fv_seq_cfg[6:5]);
    end else begin
      fv_state_in_range = in_range(fv_next, m_split_i);
      fv_entry_in_range = in_range(fv_seq_cfg[4:0], m_split_i);
      fv_bp_in_range    = in_range(fv_ntt, m_split_i);
    end
  end

  // ---------------------------------------------------------------------------
  // Helper logic: datapath next values (every clock, running or halted)
  // ---------------------------------------------------------------------------

  // Timer helpers
  logic        fv_t1_tick, fv_t2_tick, fv_t1_mp, fv_t1_mc, fv_t2_mp, fv_t2_mc;
  logic        fv_t1_restart, fv_t2_restart, fv_t1_stop, fv_t2_stop;
  logic [16:0] fv_t1_per_eff;
  // Counter helpers
  logic [15:0] fv_cnt_n;
  logic        fv_ldp, fv_ldf, fv_ldb, fv_dec, fv_inc, fv_ldf_pop, fv_fa_empty_set;
  logic        fv_cnt_conflict;
  // SA helpers
  logic [15:0] fv_sa_sr_n;
  logic [4:0]  fv_sa_bc_n;
  logic        fv_sa_valid_n, fv_sa_armed_n, fv_sa_skip_n, fv_sa_sh, fv_sa_at_last;
  logic        fv_sa_pop, fv_sa_reload, fv_sa_shifted, fv_skip_pop, fv_sa_conflict;
  logic [7:0]  fv_sa_hold_n;
  // SB helpers
  logic [15:0] fv_sb_sr_n, fv_sb_word, fv_sb_smp;
  logic [16:0] fv_sb_wide;
  logic [4:0]  fv_sb_bc_n;
  logic        fv_sb_armed_n, fv_sb_done_n, fv_sb_last_n, fv_sb_push, fv_sb_captured, fv_sb_ev;
  logic        fv_sb_conflict;
  // FIFO helpers
  logic [16:0] fv_fa_mem_n [0:3];
  logic [2:0]  fv_fa_cnt_n;
  logic        fv_fa_pop, fv_fa_ovr_set;
  logic [1:0]  fv_fa_consumers;
  logic [16:0] fv_fb_mem_n [0:1];
  logic [1:0]  fv_fb_kind_n [0:1];
  logic [1:0]  fv_fb_cnt_n, fv_fb_writes;
  logic [15:0] fv_fbnew_n;
  logic        fv_fb_ovr_set, fv_fb_pop;
  // Flags
  logic [2:0]  fv_err_set, fv_err_n, fv_ntf_set, fv_ntf_n;
  // Outputs
  logic [1:0]  fv_mode_n [0:5];
  logic [5:0]  fv_v_n, fv_oe_n, fv_q_n, fv_qoe_n, fv_val_base, fv_val_fin;
  logic [7:0]  fv_tap_n;
  logic        fv_tap_oe_n, fv_clk1, fv_clk2;

  function automatic logic tmr_tick(input logic [1:0] psc, input logic [2:0] tick);
    return (psc == 2'd0) ? 1'b1 : tick[psc - 2'd1];
  endfunction

  // Restart event (RST_SEL: E0-E3, other P, other C) from the event register
  function automatic logic rst_event(input logic [2:0] sel, input logic [3:0] e,
                                     input logic op, input logic oc);
    case (sel)
      3'd4: return op;
      3'd5: return oc;
      3'd6, 3'd7: return 1'b0;      // MODEL CHOICE: codes 6, 7 are not defined
      default: return e[sel[1:0]];
    endcase
  endfunction

  // Counter event (DEC_SEL / INC_SEL: E0-E3, T1P, T2P, SA shift, SB capture)
  function automatic logic cnt_event(input logic [2:0] sel, input logic [3:0] e,
                                     input logic t1p, input logic t2p,
                                     input logic sash, input logic sbcap);
    case (sel)
      3'd4: return t1p;
      3'd5: return t2p;
      3'd6: return sash;
      3'd7: return sbcap;
      default: return e[sel[1:0]];
    endcase
  endfunction

  always_comb begin
    // ------------------------------------------------------------------------
    // SA (SC-SA-01, O-02 priority SA > SKIP > LDF, SC-ACT-03 LOAD > STOP > STEP)
    // ------------------------------------------------------------------------
    fv_sa_sh      = shf_event(fv_sa_cfg[9:7], fv_evr_e, fv_evr_t1p, fv_evr_t1c, fv_evr_t2p, fv_evr_t2c);
    fv_sa_at_last = fv_sa_valid && (fv_sa_bc + fv_sa_l >= fv_sa_n);
    fv_sa_sr_n    = fv_sa_sr;
    fv_sa_bc_n    = fv_sa_bc;
    fv_sa_valid_n = fv_sa_valid;
    fv_sa_armed_n = fv_sa_armed;
    fv_sa_skip_n  = fv_sa_skip;
    fv_sa_pop     = 1'b0;
    fv_sa_reload  = 1'b0;
    fv_sa_shifted = 1'b0;
    if (fv_uop[U_SA_LOAD]) begin
      fv_sa_armed_n = 1'b1;
      if (fv_fa_ne) begin
        fv_sa_sr_n = fv_fa_head; fv_sa_bc_n = 5'd0; fv_sa_valid_n = 1'b1;
        fv_sa_skip_n = fv_sa_cfg[11]; fv_sa_pop = 1'b1;
      end else fv_sa_valid_n = 1'b0;
    end else if (fv_uop[U_SA_STOP]) begin
      fv_sa_valid_n = 1'b0; fv_sa_armed_n = 1'b0;
    end else if (fv_uop[U_SA_STEP] || (fv_sa_sh && fv_sa_armed)) begin
      if (fv_sa_sh && fv_sa_skip && !fv_uop[U_SA_STEP])
        fv_sa_skip_n = 1'b0;
      else if ((!fv_sa_valid || fv_sa_at_last) && fv_sa_cfg[10] && fv_sa_armed) begin
        if (fv_fa_ne) begin
          fv_sa_sr_n = fv_fa_head; fv_sa_bc_n = 5'd0; fv_sa_valid_n = 1'b1;
          fv_sa_skip_n = 1'b0; fv_sa_pop = 1'b1; fv_sa_reload = 1'b1;
        end else fv_sa_valid_n = 1'b0;
        fv_sa_shifted = fv_sa_at_last;
      end else if (fv_sa_at_last) begin
        fv_sa_valid_n = 1'b0; fv_sa_armed_n = 1'b0; fv_sa_shifted = 1'b1;
      end else if (fv_sa_valid) begin
        fv_sa_sr_n = fv_sa_cfg[4] ? (fv_sa_sr << fv_sa_l) : (fv_sa_sr >> fv_sa_l);
        fv_sa_bc_n = fv_sa_bc + fv_sa_l;
        fv_sa_shifted = 1'b1;
      end
    end
    fv_sa_hold_n = fv_sa_valid_n ? fv_sa_hold : (fv_sa_valid ? fv_sa_grp : fv_sa_hold);
    fv_skip_pop  = fv_uop[U_SA_SKIP] && !fv_uop[U_SA_LOAD] && fv_fa_ne;
    fv_sa_conflict = (fv_uop[U_SA_LOAD] && (fv_uop[U_SA_STOP] || fv_uop[U_SA_STEP] || fv_sa_sh)) ||
                     (fv_uop[U_SA_STOP] && (fv_uop[U_SA_STEP] || fv_sa_sh));

    // ------------------------------------------------------------------------
    // SB (SC-SB-01; bit count saturates at N, D-SC-16)
    // ------------------------------------------------------------------------
    fv_sb_ev   = shf_event(fv_sb_cfg[9:7], fv_evr_e, fv_evr_t1p, fv_evr_t1c, fv_evr_t2p, fv_evr_t2c);
    fv_sb_smp  = (in_r_i >> fv_sb_cfg[14:11]) & ((16'd1 << fv_sb_l) - 16'd1);
    // MSB first: shift left by LANES, new bits at the bottom, keep the low N bits
    fv_sb_wide = (({1'b0, fv_sb_sr} << fv_sb_l) | {1'b0, fv_sb_smp}) & ((17'd1 << fv_sb_n) - 17'd1);
    fv_sb_sr_n = fv_sb_sr;
    fv_sb_bc_n = fv_sb_bc;
    fv_sb_armed_n = fv_sb_armed;
    fv_sb_done_n  = fv_sb_cfg[10] ? 1'b0 : fv_sb_done;
    fv_sb_last_n  = fv_sb_last;
    fv_sb_push    = 1'b0;
    fv_sb_word    = 16'd0;
    fv_sb_captured = 1'b0;
    if (fv_uop[U_SB_ARM]) begin
      fv_sb_bc_n = 5'd0; fv_sb_sr_n = 16'd0; fv_sb_armed_n = 1'b1; fv_sb_done_n = 1'b0;
    end else if (fv_uop[U_SB_PUSH]) begin
      if (fv_sb_bc != 5'd0) begin
        fv_sb_push = 1'b1;
        fv_sb_word = fv_sb_cfg[4] ? fv_sb_sr : (fv_sb_sr >> (fv_sb_n - fv_sb_bc));
      end
      fv_sb_bc_n = 5'd0; fv_sb_sr_n = 16'd0; fv_sb_done_n = 1'b0;
    end else if (fv_uop[U_SB_STOP]) begin
      fv_sb_armed_n = 1'b0;
    end else if (fv_uop[U_SB_STEP] || (fv_sb_ev && fv_sb_armed)) begin
      if (fv_sb_cfg[4])
        fv_sb_sr_n = fv_sb_wide[15:0];
      else
        fv_sb_sr_n = (fv_sb_sr >> fv_sb_l) | (fv_sb_smp << (fv_sb_n - fv_sb_l));
      fv_sb_last_n   = fv_sb_smp[0];
      fv_sb_captured = 1'b1;
      fv_sb_bc_n     = (fv_sb_bc + fv_sb_l >= fv_sb_n) ? fv_sb_n : (fv_sb_bc + fv_sb_l);
      if (fv_sb_bc + fv_sb_l >= fv_sb_n) begin
        fv_sb_done_n = 1'b1;
        if (fv_sb_cfg[10]) begin
          fv_sb_push = 1'b1; fv_sb_word = fv_sb_sr_n;
          fv_sb_bc_n = 5'd0; fv_sb_sr_n = 16'd0;
        end else fv_sb_armed_n = 1'b0;
      end
    end
    fv_sb_conflict = (fv_uop[U_SB_ARM]  && (fv_uop[U_SB_PUSH] || fv_uop[U_SB_STOP] || fv_uop[U_SB_STEP] || fv_sb_ev)) ||
                     (fv_uop[U_SB_PUSH] && (fv_uop[U_SB_STOP] || fv_uop[U_SB_STEP] || fv_sb_ev)) ||
                     (fv_uop[U_SB_STOP] && (fv_uop[U_SB_STEP] || fv_sb_ev));

    // ------------------------------------------------------------------------
    // Counter (SC-CNT-01; LDP > LDF > LDB > INC/DEC)
    // ------------------------------------------------------------------------
    fv_ldp = fv_uop[U_CNT_LDP];
    fv_ldf = fv_uop[U_CNT_LDF] && !fv_ldp;
    fv_ldb = fv_uop[U_CNT_LDB] && !fv_ldp && !fv_uop[U_CNT_LDF];
    fv_dec = fv_uop[U_CNT_DEC] ||
             (fv_cnt_ctl[0] && cnt_event(fv_cnt_ctl[3:1], fv_evr_e, fv_evr_t1p, fv_evr_t2p, fv_sa_shifted, fv_sb_captured));
    fv_inc = fv_uop[U_CNT_INC] ||
             (fv_cnt_ctl[4] && cnt_event(fv_cnt_ctl[7:5], fv_evr_e, fv_evr_t1p, fv_evr_t2p, fv_sa_shifted, fv_sb_captured));
    fv_ldf_pop      = fv_ldf && fv_fa_ne;
    fv_fa_empty_set = fv_ldf && !fv_fa_ne;
    fv_cnt_n = fv_cnt;
    if (fv_ldp)                fv_cnt_n = fv_cnt_pre;
    else if (fv_ldf)           fv_cnt_n = fv_fa_ne ? fv_fa_head : fv_cnt;
    else if (fv_ldb)           fv_cnt_n = fv_sb_sr;
    else if (fv_dec && !fv_inc) fv_cnt_n = (fv_cnt_ctl[8] || fv_cnt != 16'd0)      ? fv_cnt - 16'd1 : fv_cnt;
    else if (fv_inc && !fv_dec) fv_cnt_n = (fv_cnt_ctl[8] || fv_cnt != 16'hFFFF)   ? fv_cnt + 16'd1 : fv_cnt;
    fv_cnt_conflict = (32'(fv_uop[U_CNT_LDP]) + 32'(fv_uop[U_CNT_LDF]) + 32'(fv_uop[U_CNT_LDB]) +
                       32'(fv_dec) + 32'(fv_inc)) >= 2;

    // ------------------------------------------------------------------------
    // Timers (SC-TMR-01..03)
    // ------------------------------------------------------------------------
    fv_t1_tick    = tmr_tick(fv_t1_ctl[5:4], tick_i);
    fv_t2_tick    = tmr_tick(fv_t2_ctl[5:4], tick_i);
    fv_t1_per_eff = {1'b0, fv_t1_per} + {16'd0, fv_t1_ext};
    fv_t1_mp = fv_t1_run && fv_t1_tick && (fv_t1_cnt == fv_t1_per_eff);
    fv_t1_mc = fv_t1_run && fv_t1_tick && (fv_t1_cnt == {1'b0, fv_t1_cmp});
    fv_t2_mp = fv_t2_run && fv_t2_tick && (fv_t2_cnt == fv_t2_per);
    fv_t2_mc = fv_t2_run && fv_t2_tick && (fv_t2_cnt == fv_t2_cmp);
    fv_t1_restart = fv_uop[U_T1_GO] ||
                    (fv_t1_ctl[6] && rst_event(fv_t1_ctl[9:7], fv_evr_e, fv_evr_t2p, fv_evr_t2c));
    fv_t2_restart = fv_uop[U_T2_GO] ||
                    (fv_t2_ctl[6] && rst_event(fv_t2_ctl[9:7], fv_evr_e, fv_evr_t1p, fv_evr_t1c));
    // burst end: GATE and the counter reaches 0 (SC-TMR-01, §10.8)
    fv_t1_stop = fv_uop[U_T1_STOP] || (fv_t1_ctl[10] && fv_t1_mp) ||
                 (fv_t1_ctl[11] && fv_cnt_n == 16'd0 && fv_cnt != 16'd0);
    fv_t2_stop = fv_uop[U_T2_STOP] || (fv_t2_ctl[10] && fv_t2_mp) ||
                 (fv_t2_ctl[11] && fv_cnt_n == 16'd0 && fv_cnt != 16'd0);
    fv_clk1 = fv_t1_wave && !(fv_t1_ctl[11] && fv_cnt == 16'd0);      // SC-TMR-02
    fv_clk2 = fv_t2_wave && !(fv_t2_ctl[11] && fv_cnt == 16'd0);

    // ------------------------------------------------------------------------
    // FIFO A (SC-FA-02..05, O-02: one pop per clock, every consumer reads the head)
    // ------------------------------------------------------------------------
    fv_fa_consumers = 2'(32'(fv_sa_pop) + 32'(fv_skip_pop) + 32'(fv_ldf_pop));
    fv_fa_pop     = fv_sa_pop || fv_skip_pop || fv_ldf_pop;
    fv_fa_ovr_set = fv_fa_push && fv_fa_cnt == 3'd4;
    for (int i = 0; i < 4; i++) fv_fa_mem_n[i] = fv_fa_mem[i];
    fv_fa_cnt_n = fv_fa_cnt;
    if (fv_fa_pop) begin
      for (int i = 0; i < 3; i++) fv_fa_mem_n[i] = fv_fa_mem[i+1];
      fv_fa_cnt_n = fv_fa_cnt - 3'd1;
    end
    if (fv_fa_push && !fv_fa_ovr_set) begin
      fv_fa_mem_n[2'(fv_fa_cnt_n)] = {fv_fa_push_tag, wdata_i};
      fv_fa_cnt_n = fv_fa_cnt_n + 3'd1;
    end

    // ------------------------------------------------------------------------
    // FIFO B (SC-FB-02..04): writers in the order SB word, MARK, CAP, each one
    // accepted while a slot is free. MODEL CHOICE: a bus pop of the same clock
    // does not free a slot for the writers (as for FIFO A, SC-FA-05).
    // ------------------------------------------------------------------------
    begin
      logic [1:0] c;
      logic [16:0] w [0:2];
      logic [1:0]  kd [0:2];
      logic        v [0:2];
      w[0] = {1'b0, fv_sb_word};              kd[0] = FB_KIND_SB;   v[0] = fv_sb_push;
      w[1] = {1'b1, 11'd0, fv_state};         kd[1] = FB_KIND_MARK; v[1] = fv_uop[U_MARK];
      w[2] = {1'b0, fv_cnt};                  kd[2] = FB_KIND_CAP;  v[2] = fv_uop[U_CAP];
      for (int i = 0; i < 2; i++) begin fv_fb_mem_n[i] = fv_fb_mem[i]; fv_fb_kind_n[i] = fv_fb_kind[i]; end
      c = fv_fb_cnt;
      fv_fbnew_n    = fv_fbnew;
      fv_fb_ovr_set = 1'b0;
      fv_fb_writes  = 2'd0;
      for (int i = 0; i < 3; i++)
        if (v[i]) begin
          fv_fb_writes = fv_fb_writes + 2'd1;
          if (c < 2'd2) begin
            fv_fb_mem_n[c[0]] = w[i]; fv_fb_kind_n[c[0]] = kd[i];
            fv_fbnew_n = w[i][15:0];
            c = c + 2'd1;
          end else fv_fb_ovr_set = 1'b1;
        end
      fv_fb_pop = fv_rd && addr_i == OFF_FB_POP && fv_fb_cnt != 2'd0;
      if (fv_fb_pop) begin
        fv_fb_mem_n[0] = fv_fb_mem_n[1]; fv_fb_kind_n[0] = fv_fb_kind_n[1];
        c = c - 2'd1;
      end
      fv_fb_cnt_n = c;
    end

    // ------------------------------------------------------------------------
    // Flags (SC-STS-01/02, D-SC-12: a set wins over a same-clock clear)
    // ------------------------------------------------------------------------
    fv_err_set = {fv_fa_ovr_set, fv_fb_ovr_set, fv_fa_empty_set};
    fv_err_n   = (fv_err & ~{3{fv_c_clr}}) | fv_err_set;
    fv_ntf_set = fv_uop[U_NTF1 +: 3];
    fv_ntf_n   = (fv_ntf & ~fv_ack) | fv_ntf_set;

    // ------------------------------------------------------------------------
    // Output stage (SC-OUT-01..05): codes apply to mode / v / oe; the value
    // uses the current SA and AUX registers; q and qoe are registered
    // ------------------------------------------------------------------------
    for (int k = 0; k < 6; k++) begin
      logic [2:0] cd;
      cd = fv_code[3*k +: 3];
      fv_mode_n[k] = fv_mode[k];
      fv_v_n[k]    = fv_v[k];
      fv_oe_n[k]   = fv_oe[k];
      case (cd)
        3'd1: begin fv_mode_n[k] = MODE_VAL; fv_v_n[k] = 1'b0; fv_oe_n[k] = 1'b1; end
        3'd2: begin fv_mode_n[k] = MODE_VAL; fv_v_n[k] = 1'b1; fv_oe_n[k] = 1'b1; end
        3'd3: begin fv_mode_n[k] = MODE_VAL; fv_oe_n[k] = 1'b0; end
        3'd4: begin fv_mode_n[k] = MODE_VAL; fv_v_n[k] = !(fv_q[k] ^ fv_out[k][1]); fv_oe_n[k] = 1'b1; end
        3'd5: begin fv_mode_n[k] = MODE_SA;  fv_oe_n[k] = 1'b1; end
        3'd6: begin fv_mode_n[k] = MODE_AUX; fv_oe_n[k] = 1'b1; end
        // 7: mode = INIT (SA -> SA, AUX -> AUX, else VAL), v = IDLE for every INIT,
        // oe = INIT != Z (Impl spec §4.13)
        3'd7: begin
                fv_v_n[k] = fv_out[k][0];
                case (fv_out[k][6:5])
                  2'd0: begin fv_mode_n[k] = MODE_VAL; fv_oe_n[k] = 1'b1; end
                  2'd1: begin fv_mode_n[k] = MODE_SA;  fv_oe_n[k] = 1'b1; end
                  2'd2: begin fv_mode_n[k] = MODE_AUX; fv_oe_n[k] = 1'b1; end
                  default: begin fv_mode_n[k] = MODE_VAL; fv_oe_n[k] = 1'b0; end
                endcase
              end
        default: ;
      endcase
    end
    // Logical values without NPART (an NPART output counts as 0 here)
    for (int k = 0; k < 6; k++) begin
      logic a;
      case (fv_out[k][4:2])
        3'd0: a = fv_clk1;
        3'd1: a = fv_clk2;
        3'd2: a = fv_sa_lane[0] ^ fv_clk1;                // MANCH
        3'd4: a = fv_sb_last;                             // SBBIT
        3'd5: a = in_r_i[fv_evu[0][3:0]];                 // E0LVL
        3'd6: a = in_r_i[fv_evu[1][3:0]];                 // E1LVL
        default: a = 1'b0;                                // NPART (below), ZERO
      endcase
      fv_val_base[k] = (fv_mode_n[k] == MODE_VAL) ? fv_v_n[k] :
                       (fv_mode_n[k] == MODE_SA)  ? fv_sa_lane[fv_out[k][9:7]] :
                       (fv_mode_n[k] == MODE_AUX) ? a : 1'b0;
    end
    // NPART: the inverse of output k xor 1's logical value of the same clock
    // (SC-OUT-03). In index order k = 0..5 (Impl spec §4.13): output k xor 1 counts
    // with its final value if k xor 1 < k, else with its value before NPART (0 for an
    // NPART output). So a pair with both outputs on NPART (D-SC-20) gives output
    // 2j = 1 and output 2j+1 = 0 (logical values).
    for (int k = 0; k < 6; k++) begin
      logic val;
      if (fv_mode_n[k] == MODE_AUX && fv_out[k][4:2] == 3'd3)
        val = ((k ^ 1) < k) ? !fv_val_fin[k ^ 1] : !fv_val_base[k ^ 1];
      else
        val = fv_val_base[k];
      fv_val_fin[k] = val;
      fv_q_n[k]   = val ^ fv_out[k][1];
      fv_qoe_n[k] = (fv_mode_n[k] == MODE_SA && fv_out[k][10]) ? fv_sa_lane[4'(fv_out[k][9:7]) + 4'd1] : fv_oe_n[k];
    end
    fv_tap_n    = (IS_MASTER != 0) ? fv_sa_lane[7:0] : 8'd0;
    fv_tap_oe_n = (IS_MASTER != 0) ? fv_qoe_n[5] : 1'b0;
    // Output hold (Impl spec v1.1 §4.13, D-SC-21): from rst_n to the first SOFT_RESET
    // q, qoe, taps and tap_oe stay 0, applied after NPART; mode, v and oe are not
    // held. The SOFT_RESET clock takes the §4.15 values (register update below).
    if (!fv_srst_seen && !fv_c_srst) begin
      fv_q_n = 6'd0; fv_qoe_n = 6'd0; fv_tap_n = 8'd0; fv_tap_oe_n = 1'b0;
    end
  end

  // ---------------------------------------------------------------------------
  // Helper logic: model register update
  // ---------------------------------------------------------------------------

  // rst_n clears everything (halted, state 0, entry 1, q = qoe = 0, Impl spec §4.15);
  // SOFT_RESET and FLUSH override the other updates of their clock (D-SC-11)
  always_ff @(posedge clk) begin
    if (!rst_n) begin
      for (int i = 0; i < CFG_WORDS; i++) fv_cfg[i] <= 16'd0;
      for (int i = 0; i < 16; i++) fv_prog[i] <= 32'd0;
      fv_mb <= 4'd0;
      fv_halted <= 1'b1; fv_step_q <= 1'b0; fv_bp_hit <= 1'b0;
      fv_state <= 5'd0; fv_entry <= 1'b1;
      fv_evr_e <= 4'd0; fv_evr_t1p <= 1'b0; fv_evr_t1c <= 1'b0;
      fv_evr_t2p <= 1'b0; fv_evr_t2c <= 1'b0; fv_evr_err <= 1'b0;
      fv_sticky <= 4'd0; fv_ext_st <= 1'b0;
      fv_t1_cnt <= 17'd0; fv_t2_cnt <= 16'd0;
      fv_t1_run <= 1'b0; fv_t2_run <= 1'b0; fv_t1_wave <= 1'b0; fv_t2_wave <= 1'b0;
      fv_t1_ext <= 1'b0; fv_t1_acc <= 8'd0;
      fv_cnt <= 16'd0;
      fv_sa_sr <= 16'd0; fv_sa_bc <= 5'd0; fv_sa_valid <= 1'b0; fv_sa_armed <= 1'b0;
      fv_sa_skip <= 1'b0; fv_sa_hold <= 8'd0;
      fv_sb_sr <= 16'd0; fv_sb_bc <= 5'd0; fv_sb_armed <= 1'b0; fv_sb_done <= 1'b0; fv_sb_last <= 1'b0;
      for (int i = 0; i < 4; i++) fv_fa_mem[i] <= 17'd0;
      fv_fa_cnt <= 3'd0;
      for (int i = 0; i < 2; i++) begin fv_fb_mem[i] <= 17'd0; fv_fb_kind[i] <= 2'd0; end
      fv_fb_cnt <= 2'd0; fv_fbnew <= 16'd0;
      fv_err <= 3'd0; fv_ntf <= 3'd0; fv_sig <= 2'd0;
      for (int k = 0; k < 6; k++) fv_mode[k] <= MODE_VAL;
      fv_v <= 6'd0; fv_oe <= 6'd0; fv_q <= 6'd0; fv_qoe <= 6'd0;
      fv_tap <= 8'd0; fv_tap_oe <= 1'b0;
    end else begin
      // Shadows and mailbox
      if (fv_cfg_applied) fv_cfg[fv_cfg_idx] <= wdata_i;
      if (fv_prog_applied) begin
        if (addr_i[0]) fv_prog[fv_prog_row][31:16] <= wdata_i;
        else           fv_prog[fv_prog_row][15:0]  <= wdata_i;
      end
      if (fv_mb_wr) fv_mb <= wdata_i[3:0];

      // Run control (D-SC-9, D-SC-10: STEP executes in W+1; O-03 bp_hit clear rule:
      // cleared by an accepted run or step, so not by a run or STEP a 32/0 partner
      // ignores, Impl spec §4.3 bp_hit_n)
      fv_halted <= fv_halt_src ? 1'b1 : fv_run_src ? 1'b0 : fv_halted;
      fv_step_q <= fv_c_step && fv_halted_eff && !fv_run_src && !fv_partner_m32;
      fv_bp_hit <= fv_bp_now ||
                   (fv_bp_hit && !(fv_run_src ||
                                   (fv_c_step && fv_halted_eff && !fv_partner_m32)));

      // Sequencer
      if (fv_running) begin
        fv_state <= fv_next;
        fv_entry <= fv_next_entry;
      end

      // Event register, sticky bits, sticky EXT (clear wins). Sticky bits take the
      // event register, not the raw event: an event of clock N is in evr_e from N+1
      // and in sticky from N+2 (SC-EVU-02, SC-EVU-03, Impl spec §4.5)
      fv_evr_e   <= fv_e;
      fv_evr_t1p <= fv_t1_mp; fv_evr_t1c <= fv_t1_mc;
      fv_evr_t2p <= fv_t2_mp; fv_evr_t2c <= fv_t2_mc;
      fv_evr_err <= fv_err_set != 3'd0;
      for (int k = 0; k < 4; k++)
        fv_sticky[k] <= (fv_sticky[k] || fv_evr_e[k]) && !(fv_consume[k] || fv_uop[U_CLR_E0 + 5'(k)]);
      fv_ext_st <= (fv_ext_st || fv_ext_level) && !(fv_consume_ext || fv_uop[U_CLR_EXT]);

      // Timers
      if (fv_t1_restart) begin
        fv_t1_cnt <= {13'd0, fv_t1_ctl[3:0]}; fv_t1_run <= 1'b1; fv_t1_wave <= 1'b0;
      end else begin
        if (fv_t1_stop) fv_t1_run <= 1'b0;
        if (fv_t1_mp) begin
          fv_t1_cnt <= 17'd0;
          {fv_t1_ext, fv_t1_acc} <= {1'b0, fv_t1_acc} + {1'b0, fv_t1_frac};
        end else if (fv_t1_run && !fv_t1_stop && fv_t1_tick) fv_t1_cnt <= fv_t1_cnt + 17'd1;
        if (fv_t1_mc) fv_t1_wave <= 1'b1;
        if (fv_t1_mp) fv_t1_wave <= 1'b0;
      end
      if (fv_t2_restart) begin
        fv_t2_cnt <= {12'd0, fv_t2_ctl[3:0]}; fv_t2_run <= 1'b1; fv_t2_wave <= 1'b0;
      end else begin
        if (fv_t2_stop) fv_t2_run <= 1'b0;
        if (fv_t2_mp) fv_t2_cnt <= 16'd0;
        else if (fv_t2_run && !fv_t2_stop && fv_t2_tick) fv_t2_cnt <= fv_t2_cnt + 16'd1;
        if (fv_t2_mc) fv_t2_wave <= 1'b1;
        if (fv_t2_mp) fv_t2_wave <= 1'b0;
      end

      // Counter, SA, SB
      fv_cnt <= fv_cnt_n;
      fv_sa_sr <= fv_sa_sr_n; fv_sa_bc <= fv_sa_bc_n; fv_sa_valid <= fv_sa_valid_n;
      fv_sa_armed <= fv_sa_armed_n; fv_sa_skip <= fv_sa_skip_n; fv_sa_hold <= fv_sa_hold_n;
      fv_sb_sr <= fv_sb_sr_n; fv_sb_bc <= fv_sb_bc_n; fv_sb_armed <= fv_sb_armed_n;
      fv_sb_done <= fv_sb_done_n; fv_sb_last <= fv_sb_last_n;

      // FIFOs (FLUSH empties the FIFO, overriding the clock's pushes and pops)
      for (int i = 0; i < 4; i++) fv_fa_mem[i] <= fv_fa_mem_n[i];
      fv_fa_cnt <= fv_c_fla ? 3'd0 : fv_fa_cnt_n;
      for (int i = 0; i < 2; i++) begin fv_fb_mem[i] <= fv_fb_mem_n[i]; fv_fb_kind[i] <= fv_fb_kind_n[i]; end
      fv_fb_cnt <= fv_c_flb ? 2'd0 : fv_fb_cnt_n;
      fv_fbnew  <= fv_fbnew_n;

      // Flags and SIG
      fv_err <= fv_err_n;
      fv_ntf <= fv_ntf_n;
      fv_sig <= {fv_uop[U_SIG1], fv_uop[U_SIG0]};

      // Outputs and taps
      for (int k = 0; k < 6; k++) fv_mode[k] <= fv_mode_n[k];
      fv_v <= fv_v_n; fv_oe <= fv_oe_n; fv_q <= fv_q_n; fv_qoe <= fv_qoe_n;
      fv_tap <= fv_tap_n; fv_tap_oe <= fv_tap_oe_n;

      // SOFT_RESET (SC-WIN-03, Impl spec §4.15 value list): overrides the above;
      // keeps halted, step, bp_hit, error / notify flags, mailbox, FBNEW (D-SC-18)
      if (fv_c_srst) begin
        fv_state <= fv_seq_cfg[4:0]; fv_entry <= 1'b1;
        fv_evr_e <= 4'd0; fv_evr_t1p <= 1'b0; fv_evr_t1c <= 1'b0;
        fv_evr_t2p <= 1'b0; fv_evr_t2c <= 1'b0; fv_evr_err <= 1'b0;
        fv_sticky <= 4'd0; fv_ext_st <= 1'b0;
        fv_t1_cnt <= 17'd0; fv_t2_cnt <= 16'd0;
        fv_t1_run <= 1'b0; fv_t2_run <= 1'b0; fv_t1_wave <= 1'b0; fv_t2_wave <= 1'b0;
        fv_t1_ext <= 1'b0; fv_t1_acc <= 8'd0;
        fv_cnt <= 16'd0;
        fv_sa_sr <= 16'd0; fv_sa_bc <= 5'd0; fv_sa_valid <= 1'b0; fv_sa_armed <= 1'b0;
        fv_sa_skip <= 1'b0; fv_sa_hold <= 8'd0;
        fv_sb_sr <= 16'd0; fv_sb_bc <= 5'd0; fv_sb_armed <= 1'b0; fv_sb_done <= 1'b0; fv_sb_last <= 1'b0;
        fv_fa_cnt <= 3'd0; fv_fb_cnt <= 2'd0;
        fv_sig <= 2'd0;
        for (int k = 0; k < 6; k++) begin
          case (fv_out[k][6:5])
            2'd1:    fv_mode[k] <= MODE_SA;
            2'd2:    fv_mode[k] <= MODE_AUX;
            default: fv_mode[k] <= MODE_VAL;
          endcase
          fv_v[k]   <= fv_out[k][0];
          fv_oe[k]  <= fv_out[k][6:5] != 2'd3;
          fv_q[k]   <= fv_out[k][0] ^ fv_out[k][1];
          fv_qoe[k] <= fv_out[k][6:5] != 2'd3;
        end
        // taps 0, tap_oe = qoe[5] = (OUT5.INIT != Z) (Impl spec v1.1 §4.15, D-SC-22)
        fv_tap <= 8'd0; fv_tap_oe <= (IS_MASTER != 0) && fv_out[5][6:5] != 2'd3;
      end
    end
  end

  // ---------------------------------------------------------------------------
  // Helper logic: expected read data
  // ---------------------------------------------------------------------------

  // Read data of the current offset (Requirements §10.2, Impl spec §4.1 map, O-04);
  // write-only and unused offsets read 0 (SC-WIN-06)
  logic [15:0] fv_rd_exp, fv_status;

  always_comb begin
    fv_status = {3'd0, fv_err, fv_ntf, fv_bp_hit, fv_halted_eff, fv_state};
    case (addr_i)
      OFF_STATUS:  fv_rd_exp = fv_status;
      OFF_MAILBOX: fv_rd_exp = {12'd0, fv_mb};
      OFF_FB_POP:  fv_rd_exp = fv_fb_head;
      OFF_LEVELS:  fv_rd_exp = {7'd0, fv_fb_head_tag, 2'd0, fv_fb_cnt, 1'b0, fv_fa_cnt};
      OFF_DBG_ENT: fv_rd_exp = {9'd0, fv_fa_head_tag, fv_ext_st, fv_sticky, fv_entry};
      OFF_DBG_CNT: fv_rd_exp = fv_cnt;
      OFF_DBG_T1:  fv_rd_exp = fv_t1_cnt[15:0];
      OFF_DBG_T2:  fv_rd_exp = fv_t2_cnt;
      OFF_DBG_SA:  fv_rd_exp = fv_sa_sr;
      OFF_DBG_SB:  fv_rd_exp = fv_sb_sr;
      OFF_DBG_FAH: fv_rd_exp = fv_fa_head;
      OFF_DBG_EVR: fv_rd_exp = {7'd0, fv_evr_err, fv_evr_t2c, fv_evr_t2p, fv_evr_t1c, fv_evr_t1p, fv_evr_e};
      default:     fv_rd_exp = 16'd0;
    endcase
  end

  // ---------------------------------------------------------------------------
  // Helper logic: partner read-out
  // ---------------------------------------------------------------------------

  // Partner rows on lo_o / hi_o: own state[2:0] or m_state_i by the split (SC-PRG-03/04)
  logic [31:0] fv_lo_exp, fv_hi_exp;
  always_comb begin
    fv_lo_exp = (m_split_i == 2'd0) ? fv_prog[{1'b0, fv_state[2:0]}] : fv_prog[{1'b0, m_state_i}];
    fv_hi_exp = (m_split_i == 2'd2) ? fv_prog[{1'b1, m_state_i}]     : fv_prog[{1'b1, fv_state[2:0]}];
  end


  // ---------------------------------------------------------------------------
  // Helper logic: model values used by the properties
  // ---------------------------------------------------------------------------

  // NTF ack write with any bit set; SA / SB holding a partly shifted word (P-1)
  logic fv_ntf_ack_any, fv_sa_partial, fv_sb_partial;
  assign fv_ntf_ack_any = fv_ack != 3'd0;
  assign fv_sa_partial  = fv_sa_armed && fv_sa_valid && fv_sa_bc != 5'd0;
  assign fv_sb_partial  = fv_sb_armed && fv_sb_bc != 5'd0 && fv_sb_bc < fv_sb_n;

  // Writer of the FIFO B head word (FB_KIND_*), 0 if empty
  logic [1:0] fv_fb_head_kind;
  assign fv_fb_head_kind = (fv_fb_cnt != 2'd0) ? fv_fb_kind[0] : 2'd0;

  // Per output k: mode and configuration bits of the current clock
  logic [5:0] fv_out_sa_mode, fv_out_aux_mode, fv_out_aux_clk, fv_out_npart, fv_out_oe_lane;
  logic [5:0] fv_out_inv, fv_out_init_z;
  always_comb
    for (int k = 0; k < 6; k++) begin
      fv_out_sa_mode[k]  = fv_mode[k] == MODE_SA;
      fv_out_aux_mode[k] = fv_mode[k] == MODE_AUX;
      fv_out_aux_clk[k]  = fv_mode[k] == MODE_AUX && fv_out[k][4:2] <= 3'd1;
      fv_out_npart[k]    = fv_mode[k] == MODE_AUX && fv_out[k][4:2] == 3'd3;
      fv_out_oe_lane[k]  = fv_mode[k] == MODE_SA && fv_out[k][10];
      fv_out_inv[k]      = fv_out[k][1];
      fv_out_init_z[k]   = fv_out[k][6:5] == 2'd3;
    end

  // OUTk.INV of the previous clock: a bus write to INV changes q through
  // q_n = val ^ INV without any action (Impl spec §4.13, SC-OUT-01)
  logic [5:0] fv_out_inv_q;
  always_ff @(posedge clk)
    if (!rst_n) fv_out_inv_q <= 6'd0;
    else        fv_out_inv_q <= fv_out_inv;

  // ---------------------------------------------------------------------------
  // Helper logic: read scoreboard and check conditions
  // ---------------------------------------------------------------------------

  // Read accepted in the previous clock (W) and its offset; not across a reset.
  // rdata_o now holds that read's data (W+1), read from the model values of W
  logic       fv_rd_q = 1'b0;
  logic [6:0] fv_rd_addr_q;
  logic [15:0] fv_rd_exp_q;
  always_ff @(posedge clk) begin
    fv_rd_q      <= rst_n && fv_rd;
    fv_rd_addr_q <= addr_i;
    fv_rd_exp_q  <= fv_rd_exp;
  end

  // Read of offset a in W, its data now in rdata_o
  function automatic logic rd_was(input logic q, input logic [6:0] qa, input logic [6:0] a);
    return q && qa == a;
  endfunction

  logic fv_rd_status, fv_rd_mb, fv_rd_fb, fv_rd_lv, fv_rd_ent, fv_rd_cnt, fv_rd_t1, fv_rd_t2;
  logic fv_rd_sa, fv_rd_sb, fv_rd_fah, fv_rd_evr;
  assign fv_rd_status = rd_was(fv_rd_q, fv_rd_addr_q, OFF_STATUS);
  assign fv_rd_mb     = rd_was(fv_rd_q, fv_rd_addr_q, OFF_MAILBOX);
  assign fv_rd_fb     = rd_was(fv_rd_q, fv_rd_addr_q, OFF_FB_POP);
  assign fv_rd_lv     = rd_was(fv_rd_q, fv_rd_addr_q, OFF_LEVELS);
  assign fv_rd_ent    = rd_was(fv_rd_q, fv_rd_addr_q, OFF_DBG_ENT);
  assign fv_rd_cnt    = rd_was(fv_rd_q, fv_rd_addr_q, OFF_DBG_CNT);
  assign fv_rd_t1     = rd_was(fv_rd_q, fv_rd_addr_q, OFF_DBG_T1);
  assign fv_rd_t2     = rd_was(fv_rd_q, fv_rd_addr_q, OFF_DBG_T2);
  assign fv_rd_sa     = rd_was(fv_rd_q, fv_rd_addr_q, OFF_DBG_SA);
  assign fv_rd_sb     = rd_was(fv_rd_q, fv_rd_addr_q, OFF_DBG_SB);
  assign fv_rd_fah    = rd_was(fv_rd_q, fv_rd_addr_q, OFF_DBG_FAH);
  assign fv_rd_evr    = rd_was(fv_rd_q, fv_rd_addr_q, OFF_DBG_EVR);

  // Clocks since reset release (saturates at 3), to skip checks across a reset
  logic [1:0] fv_clks_out_of_rst;
  always_ff @(posedge clk)
    if (!rst_n) fv_clks_out_of_rst <= '0;
    else if (fv_clks_out_of_rst < 2'd3) fv_clks_out_of_rst <= fv_clks_out_of_rst + 2'd1;

  logic fv_out1, fv_out2, fv_out3;   // out of reset for 1, 2, 3 clocks
  assign fv_out1 = fv_clks_out_of_rst >= 2'd1;
  assign fv_out2 = fv_clks_out_of_rst >= 2'd2;
  assign fv_out3 = fv_clks_out_of_rst == 2'd3;

  // Applied write to one configuration word this clock (accepted while halted)
  logic fv_wr_sa_cfg, fv_wr_sb_cfg, fv_wr_seq_cfg;
  assign fv_wr_sa_cfg  = fv_cfg_applied && addr_i == 7'h1B;
  assign fv_wr_sb_cfg  = fv_cfg_applied && addr_i == 7'h1C;
  assign fv_wr_seq_cfg = fv_cfg_applied && addr_i == 7'h28;

  // Micro-op u in either slot of an instruction
  function automatic logic has_uop(input logic [31:0] instr, input logic [4:0] u);
    return instr[9:5] == u || instr[4:0] == u;
  endfunction

  // Number of different FIFO A consumers (SA.LOAD, SA.SKIP, CNT.LDF) in the instruction
  logic [1:0] fv_fa_cons_in_instr;
  assign fv_fa_cons_in_instr = 2'(32'(has_uop(fv_instr, U_SA_LOAD)) + 32'(has_uop(fv_instr, U_SA_SKIP)) +
                                  32'(has_uop(fv_instr, U_CNT_LDF)));

  // Set at the edge ending the first SOFT_RESET write after reset (so 1 from W+1);
  // declared with the output-stage registers
  always_ff @(posedge clk)
    if (!rst_n)         fv_srst_seen <= 1'b0;
    else if (fv_c_srst) fv_srst_seen <= 1'b1;

  // A running clock that takes the plain branch (no preemption, DISP or SOFT_RESET),
  // and its branch target C[COND] ? T : F
  logic       fv_plain_step;
  logic [4:0] fv_tf;
  assign fv_plain_step = fv_running && !fv_hit0 && !fv_hit1 && !fv_disp && !fv_c_srst;
  assign fv_tf         = fv_cond_true ? fv_instr[26:22] : fv_instr[21:17];

  // All six outputs follow a fixed value (no SA or AUX following)
  logic fv_all_val_mode;
  assign fv_all_val_mode = fv_out_sa_mode == 6'd0 && fv_out_aux_mode == 6'd0;

  // FIFO B holds a word from a clock with two or more writers (3806)
  logic fv_fb_multi;
  always_ff @(posedge clk)
    if (!rst_n || (fv_fb_cnt == 2'd0 && fv_fb_writes < 2'd2)) fv_fb_multi <= 1'b0;
    else if (fv_fb_writes >= 2'd2)                            fv_fb_multi <= 1'b1;

  // Symbolic values: any value, chosen at the start and then constant (no reset,
  // holds itself; read_slang ignores (* anyconst *)). fv_cidx: condition under
  // check (3716); fv_k: output under check, 6 and 7 check nothing (39xx)
  logic [4:0] fv_cidx;
  logic [2:0] fv_k;
  always_ff @(posedge clk) begin
    fv_cidx <= fv_cidx;
    fv_k    <= fv_k;
  end

  logic       fv_k_ok;
  logic [2:0] fv_kp, fv_code_k;
  assign fv_k_ok   = fv_k <= 3'd5;
  assign fv_kp     = fv_k ^ 3'd1;              // NPART partner of output fv_k
  assign fv_code_k = fv_code[3*fv_k +: 3];

  // Latency path starts (3914, 3915): a state waits on itself for event k (COND < 4)
  // or for T1P (COND = 4), and that event comes this clock
  logic fv_wait_self, fv_ev_wait_hit, fv_tmr_wait_hit;
  assign fv_wait_self    = fv_plain_step && !fv_cond_true && fv_instr[21:17] == fv_state &&
                           fv_instr[26:22] != fv_state;
  assign fv_ev_wait_hit  = fv_wait_self && fv_instr[31:27] < 5'd4 && fv_e[fv_instr[28:27]];
  assign fv_tmr_wait_hit = fv_wait_self && fv_instr[31:27] == 5'd4 && fv_t1_mp;

  // ---------------------------------------------------------------------------
  // Helper logic: waveform names (ASCII; GTKWave Data Format > ASCII)
  // ---------------------------------------------------------------------------

  // Bus access of this clock: "READ " / "WRITE" / "-    ", and the register name
  logic [8*5-1:0]  fv_dbg_bus_dir;
  logic [8*12-1:0] fv_dbg_bus_reg;
  always_comb begin
    fv_dbg_bus_dir = !req_i ? "-    " : dir_i ? "WRITE" : "READ ";
    fv_dbg_bus_reg = req_i ? off_name(addr_i) : "-           ";
  end

  // CTRL bits written this clock, one letter per bit (".": not set):
  // R RUN, H HALT, S STEP, X SOFT_RESET, A FLUSH_A, B FLUSH_B, E CLR_ERR
  logic [8*7-1:0] fv_dbg_ctrl;
  always_comb
    fv_dbg_ctrl = {fv_ctrl[0] ? "R" : ".", fv_ctrl[1] ? "H" : ".", fv_ctrl[2] ? "S" : ".",
                   fv_ctrl[3] ? "X" : ".", fv_ctrl[4] ? "A" : ".", fv_ctrl[5] ? "B" : ".",
                   fv_ctrl[6] ? "E" : "."};

  // Run state of the model: "RUNNING", "HALTED ", "STEP   ", "HELD32 " (32/0 partner), "RESET  "
  logic [8*7-1:0] fv_dbg_run;
  always_comb
    if (!rst_n)                                          fv_dbg_run = "RESET  ";
    else if (IS_MASTER == 0 && m_split_i == 2'd2)        fv_dbg_run = "HELD32 ";
    else if (fv_step_q)                                fv_dbg_run = "STEP   ";
    else if (fv_halted)                                fv_dbg_run = "HALTED ";
    else                                                 fv_dbg_run = "RUNNING";

  // Instruction executed this clock: condition, micro-ops, pin action
  // ("ENTRY" marks a running entry clock, where the actions fire)
  logic [8*6-1:0]  fv_dbg_cond;
  logic [8*8-1:0]  fv_dbg_opa, fv_dbg_opb;
  logic [8*10-1:0] fv_dbg_pin;
  logic [8*5-1:0]  fv_dbg_fire;
  always_comb begin
    fv_dbg_cond = cond_name(fv_instr[31:27]);
    fv_dbg_opa  = uop_name(fv_instr[9:5]);
    fv_dbg_opb  = uop_name(fv_instr[4:0]);
    fv_dbg_pin  = pin_name(fv_instr[15:13], fv_instr[12:10]);
    fv_dbg_fire = fv_fire ? "ENTRY" : "-    ";
  end

  // Where the next state comes from: "PRE0", "PRE1", "DISP", "T", "F", "HOLD"
  logic [8*4-1:0] fv_dbg_next_src;
  always_comb
    if (!fv_running)      fv_dbg_next_src = "HOLD";
    else if (fv_hit0) fv_dbg_next_src = "PRE0";
    else if (fv_hit1) fv_dbg_next_src = "PRE1";
    else if (fv_disp)     fv_dbg_next_src = "DISP";
    else                    fv_dbg_next_src = fv_cond_true ? "T   " : "F   ";

  // Split in use: "16/16", "24/8 ", "32/0 ", "SPLT3"
  logic [8*5-1:0] fv_dbg_split;
  always_comb begin
    logic [1:0] sp;
    sp = (IS_MASTER != 0) ? fv_seq_cfg[6:5] : m_split_i;
    case (sp)
      2'd0: fv_dbg_split = "16/16";
      2'd1: fv_dbg_split = "24/8 ";
      2'd2: fv_dbg_split = "32/0 ";
      default: fv_dbg_split = "SPLT3";
    endcase
  end

  // Writer of the FIFO B head word: "SB  ", "MARK", "CAP ", "-   " (empty)
  logic [8*4-1:0] fv_dbg_fb_head;
  always_comb
    case (fv_fb_head_kind)
      FB_KIND_SB:   fv_dbg_fb_head = "SB  ";
      FB_KIND_MARK: fv_dbg_fb_head = "MARK";
      FB_KIND_CAP:  fv_dbg_fb_head = "CAP ";
      default:      fv_dbg_fb_head = "-   ";
    endcase

  // Code of each output this clock ("-" none), O0 first
  logic [8*4-1:0] fv_dbg_code_o0, fv_dbg_code_o1, fv_dbg_code_o2, fv_dbg_code_o3, fv_dbg_code_o4, fv_dbg_code_o5;
  always_comb begin
    fv_dbg_code_o0 = code_name(fv_code[2:0]);
    fv_dbg_code_o1 = code_name(fv_code[5:3]);
    fv_dbg_code_o2 = code_name(fv_code[8:6]);
    fv_dbg_code_o3 = code_name(fv_code[11:9]);
    fv_dbg_code_o4 = code_name(fv_code[14:12]);
    fv_dbg_code_o5 = code_name(fv_code[17:15]);
  end

  // ---------------------------------------------------------------------------
  // wdata_i
  // ---------------------------------------------------------------------------

  // No applied write that changes SA_CFG while SA holds a partly shifted word,
  // and none that changes SB_CFG while SB holds a partly filled word (Impl spec §8.1 P-1)
  asm_3102_no_sa_cfg_change_mid_word: assume property(
    @(posedge clk) disable iff (!rst_n)
      (fv_wr_sa_cfg && wdata_i != fv_sa_cfg) -> !fv_sa_partial
  );

  // No applied write that changes SB_CFG while SB holds a partly filled word (Impl spec §8.1 P-1)
  asm_3102_no_sb_cfg_change_mid_word: assume property(
    @(posedge clk) disable iff (!rst_n)
      (fv_wr_sb_cfg && wdata_i != fv_sb_cfg) -> !fv_sb_partial
  );

  // Whenever timer Tk runs, its applied RLD <= PER (T1 and T2) (Impl spec §8.1 P-3, D-SC-19)
  asm_3103_t1_rld_le_per: assume property(
    @(posedge clk) disable iff (!rst_n)
      fv_t1_run -> ({12'd0, fv_t1_ctl[3:0]} <= fv_t1_per)
  );

  // Whenever T2 runs, its applied RLD <= PER (Impl spec §8.1 P-3, D-SC-19)
  asm_3103_t2_rld_le_per: assume property(
    @(posedge clk) disable iff (!rst_n)
      fv_t2_run -> ({12'd0, fv_t2_ctl[3:0]} <= fv_t2_per)
  );

  // An applied SA_CFG has N a multiple of LANES (N = [3:0] + 1, LANES = 1, 2, 4, 8) (Architecture §4.6 SA)
  asm_3104_sa_n_mult_lanes: assume property(
    @(posedge clk) disable iff (!rst_n)
      fv_wr_sa_cfg -> n_mult_of_lanes(wdata_i)
  );

  // An applied SB_CFG has N a multiple of LANES (Architecture §4.6 SB, "as for SA")
  asm_3105_sb_n_mult_lanes: assume property(
    @(posedge clk) disable iff (!rst_n)
      fv_wr_sb_cfg -> n_mult_of_lanes(wdata_i)
  );

  // An applied SB_CFG has PIN + LANES - 1 <= 15 (SC-SB-02, Impl spec §8.1 P-5)
  asm_3106_sb_pin_lanes_fit: assume property(
    @(posedge clk) disable iff (!rst_n)
      fv_wr_sb_cfg -> ({1'b0, wdata_i[14:11]} + lanes_of(wdata_i[6:5]) - 5'd1 <= 5'd15)
  );

  // Every state the program can reach is in range for the split in use: the next
  // state of every running clock (T, F, DISP result, PRE0/PRE1 vector), ENTRY at a
  // SOFT_RESET and BP_STATE while BP_EN (Impl spec §8.1 P-4, SC-PRG-05, Architecture §4.10)
  asm_3107_next_state_in_range: assume property(
    @(posedge clk) disable iff (!rst_n)
      fv_running -> fv_state_in_range
  );

  // SEQ_CFG.ENTRY is in range at a SOFT_RESET (Impl spec §8.1 P-4, SC-PRG-05, Architecture §4.10)
  asm_3107_entry_in_range: assume property(
    @(posedge clk) disable iff (!rst_n)
      fv_ctrl[3] -> fv_entry_in_range
  );

  // SEQ_CFG.BP_STATE is in range while BP_EN (Impl spec §8.1 P-4, SC-PRG-05, Architecture §4.10)
  asm_3107_bp_state_in_range: assume property(
    @(posedge clk) disable iff (!rst_n)
      fv_seq_cfg[7] -> fv_bp_in_range
  );

  // A state whose micro-ops include DISP is unconditional (T = F) and its T is
  // aligned to 4 (WIDTH3 = 0) or 8 (WIDTH3 = 1) (Impl spec §8.1 P-4, SC-DSP-02, Architecture §4.9)
  asm_3108_disp_state_unconditional_aligned: assume property(
    @(posedge clk) disable iff (!rst_n)
      (fv_running && has_uop(fv_instr, U_DISP)) ->
        (fv_instr[26:22] == fv_instr[21:17] &&
         (fv_disp_cfg[6] ? fv_instr[24:22] == 3'd0 : fv_instr[23:22] == 2'd0))
  );

  // No state has more than one FIFO A consumer among SA.LOAD, SA.SKIP and
  // CNT.LDF (Impl spec §8.1 P-2, O-02)
  asm_3109_one_fa_consumer_per_state: assume property(
    @(posedge clk) disable iff (!rst_n)
      fv_running -> (fv_fa_cons_in_instr <= 2'd1)
  );

  // No SA stream reload in a clock in which a CNT.LDF or SA.SKIP fires (Impl spec §8.1 P-2)
  asm_3110_no_reload_race: assume property(
    @(posedge clk) disable iff (!rst_n)
      fv_sa_reload -> !(fv_uop[U_CNT_LDF] || fv_uop[U_SA_SKIP])
  );

  // (IS_MASTER = 1) no applied SEQ_CFG write has SPLIT = 3: SPLIT = 3 is not defined by any
  // spec and is never used (Architecture §4.11, SC-PRG-03)
  asm_3111_no_split3: assume property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER != 0 && fv_wr_seq_cfg) -> (wdata_i[6:5] != 2'd3)
  );

  // (IS_MASTER = 0) m_split_i (the master's SEQ_CFG.SPLIT register) changes only in
  // the clock after a SEQ_CFG write to the master. Master and partner share addr_i /
  // wdata_i and req_i is one-hot, so this partner is not accessed in that clock
  // (sc_pair: split_o = seq_cfg[6:5], req_i one-hot; SC-PRG-03, KAN-38)
  asm_3515_m_split_change_needs_bus: assume property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER == 0 && $past(rst_n) && m_split_i != $past(m_split_i)) -> !$past(req_i)
  );

  // ---------------------------------------------------------------------------
  // rdata_o
  // ---------------------------------------------------------------------------

  // In the clock after an accepted read, rdata_o is that read's data. Mirrors 2403
  // of fv_sysbus (Impl spec §3 port timing, Sysbus spec bus protocol, BUS-02, D-BUS-9)
  ast_3115_rdata_in_w_plus_1: assert property(
    @(posedge clk) disable iff (!rst_n)
      fv_rd_q -> (rdata_o == fv_rd_exp_q)
  );

  // A read of an unused offset (0x32-0x3F, 0x60-0x7F) or of a write-only offset
  // (0x00, 0x02, 0x04, 0x05, 0x10-0x31, 0x40-0x5F) returns 0 (SC-WIN-06, Impl spec §3 bus window)
  ast_3601_unused_or_wo_reads_zero: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_q && (fv_rd_addr_q == OFF_CTRL || fv_rd_addr_q == OFF_NTF_ACK ||
                   fv_rd_addr_q == OFF_FA_PUSH || fv_rd_addr_q == OFF_FA_PUSHT ||
                   fv_rd_addr_q >= OFF_CFG_LO)) -> (rdata_o == 16'd0)
  );

  // STATUS read data: [4:0] state, [5] halted, [6] breakpoint hit, [9:7] NTF1-3,
  // [12:10] FA_EMPTY, FB_OVR, FA_OVR, unused bits 0 (Architecture §6.2, Requirements §10.2, Impl spec §3)
  ast_3602_status_read: assert property(
    @(posedge clk) disable iff (!rst_n)
      rd_was(fv_rd_q, fv_rd_addr_q, OFF_STATUS) ->
        (rdata_o == {3'd0, $past(fv_err), $past(fv_ntf), $past(fv_bp_hit),
                     $past(fv_halted_eff), $past(fv_state)})
  );

  // A MAILBOX read returns wdata_i[3:0] of the last accepted MAILBOX write (0 after
  // reset) in bits 3:0, and 0 in bits 15:4 (Architecture §6.2, SC-STS-04)
  ast_3603_mailbox_read: assert property(
    @(posedge clk) disable iff (!rst_n)
      rd_was(fv_rd_q, fv_rd_addr_q, OFF_MAILBOX) -> (rdata_o == {12'd0, $past(fv_mb)})
  );

  // LEVELS read data: FIFO A count in [3:0], FIFO B count in [7:4], FIFO B head tag
  // in [8], 0 elsewhere (Architecture §6.2, Impl spec §3 bus window)
  ast_3604_levels_read: assert property(
    @(posedge clk) disable iff (!rst_n)
      rd_was(fv_rd_q, fv_rd_addr_q, OFF_LEVELS) ->
        (rdata_o == {7'd0, $past(fv_fb_head_tag), 2'd0, $past(fv_fb_cnt), 1'b0, $past(fv_fa_cnt)})
  );

  // A read of 0x06 returns the data bits of the FIFO B head word, or 0 if FIFO B is
  // empty (SC-FB-04, Requirements §10.2, Impl spec §3 bus window)
  ast_3605_fb_pop_read: assert property(
    @(posedge clk) disable iff (!rst_n)
      rd_was(fv_rd_q, fv_rd_addr_q, OFF_FB_POP) -> (rdata_o == $past(fv_fb_head))
  );

  // Debug read data (layout: O-04 register map of Impl spec §4.1, used as a map
  // only) (SC-DBG-02, O-04, Impl spec §4.1 read map)
  // 0x08: {FIFO A head tag, sticky EXT, sticky[3:0], entry}
  ast_3606_dbg_entry_sticky: assert property(
    @(posedge clk) disable iff (!rst_n)
      rd_was(fv_rd_q, fv_rd_addr_q, OFF_DBG_ENT) ->
        (rdata_o == {9'd0, $past(fv_fa_head_tag), $past(fv_ext_st), $past(fv_sticky), $past(fv_entry)})
  );

  // 0x09: counter
  ast_3606_dbg_counter: assert property(
    @(posedge clk) disable iff (!rst_n)
      rd_was(fv_rd_q, fv_rd_addr_q, OFF_DBG_CNT) -> (rdata_o == $past(fv_cnt))
  );

  // 0x0A: T1 count[15:0]
  ast_3606_dbg_t1_count: assert property(
    @(posedge clk) disable iff (!rst_n)
      rd_was(fv_rd_q, fv_rd_addr_q, OFF_DBG_T1) -> (rdata_o == $past(fv_t1_cnt[15:0]))
  );

  // 0x0B: T2 count
  ast_3606_dbg_t2_count: assert property(
    @(posedge clk) disable iff (!rst_n)
      rd_was(fv_rd_q, fv_rd_addr_q, OFF_DBG_T2) -> (rdata_o == $past(fv_t2_cnt))
  );

  // 0x0C: SA shift register
  ast_3606_dbg_sa_sr: assert property(
    @(posedge clk) disable iff (!rst_n)
      rd_was(fv_rd_q, fv_rd_addr_q, OFF_DBG_SA) -> (rdata_o == $past(fv_sa_sr))
  );

  // 0x0D: SB shift register
  ast_3606_dbg_sb_sr: assert property(
    @(posedge clk) disable iff (!rst_n)
      rd_was(fv_rd_q, fv_rd_addr_q, OFF_DBG_SB) -> (rdata_o == $past(fv_sb_sr))
  );

  // 0x0E: FIFO A head data (0 if empty)
  ast_3606_dbg_fa_head: assert property(
    @(posedge clk) disable iff (!rst_n)
      rd_was(fv_rd_q, fv_rd_addr_q, OFF_DBG_FAH) -> (rdata_o == $past(fv_fa_head))
  );

  // 0x0F: event register {ERR, T2C, T2P, T1C, T1P, E3..E0}
  ast_3606_dbg_event_register: assert property(
    @(posedge clk) disable iff (!rst_n)
      rd_was(fv_rd_q, fv_rd_addr_q, OFF_DBG_EVR) ->
        (rdata_o == {7'd0, $past(fv_evr_err), $past(fv_evr_t2c), $past(fv_evr_t2p),
                     $past(fv_evr_t1c), $past(fv_evr_t1p), $past(fv_evr_e)})
  );

  // No read changes the sub-core except a 0x06 pop: after a read the status outputs
  // still match the model (SC-DBG-02, SC-FB-04, BUS-05, HL-05)
  ast_3607_read_no_side_effect: assert property(
    @(posedge clk) disable iff (!rst_n)
      fv_rd_q -> (fb_ne_o == (fv_fb_cnt != 2'd0) && fa_space_o == (fv_fa_cnt < 3'd4) &&
                  halted_o == fv_halted_eff && err_o == (fv_err != 3'd0) &&
                  ntf_o == (fv_ntf != 3'd0))
  );

  // A pop of 0x06 with no FIFO B write in its clock removes exactly one word
  ast_3607_fb_pop_one_word: assert property(
    @(posedge clk) disable iff (!rst_n)
      ($past(fv_fb_pop && fv_fb_writes == 2'd0 && !fv_ctrl[5] && !fv_ctrl[3]) && fv_out1) ->
        (fb_ne_o == ($past(fv_fb_cnt) == 2'd2))
  );

  // A configuration or program write accepted while the sub-core runs is ignored
  // completely (G-07, SC-WIN-01, SC-CFG-01, O-11, Impl spec §6 T6).
  // Master: a SEQ_CFG write while running leaves split_o unchanged
  ast_3608_cfg_write_running_ignored: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER != 0 && fv_out1 && $past(fv_cfg_wr && addr_i == 7'h28 && !fv_halted_eff)) ->
        (split_o == $past(split_o))
  );

  // Partner: a program write while running leaves the rows on lo_o / hi_o as modelled
  ast_3608_prog_write_running_ignored: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER == 0 && fv_out1 && $past(fv_prog_wr && !fv_halted_eff)) ->
        (lo_o == fv_lo_exp && hi_o == fv_hi_exp)
  );

  // A configuration or program write accepted while halted acts from W+1 on (1 clock,
  // bus write to latch) (Requirements §12, Impl spec §3 bus window, §6 T6).
  // Master: SEQ_CFG.SPLIT is on split_o in W+1
  ast_3609_cfg_write_halted_w_plus_1: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER != 0 && fv_out1 && $past(fv_cfg_applied && addr_i == 7'h28)) ->
        (split_o == $past(wdata_i[6:5]))
  );

  // Partner: the written program row is on lo_o / hi_o in W+1 when selected
  ast_3609_prog_write_halted_w_plus_1: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER == 0 && fv_out1 && $past(fv_prog_applied)) ->
        (lo_o == fv_lo_exp && hi_o == fv_hi_exp)
  );

  // STATUS[6] stays 1 until an accepted CTRL write with RUN or STEP (0 from W+1) or
  // a run_i strobe (0 from the next clock), unless a breakpoint hit acts in the same
  // clock (O-03, SC-DBG-01, D-SC-9, Impl spec §6 T2)
  ast_3707_bp_flag: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_status && fv_out1) -> (rdata_o[6] == $past(fv_bp_hit))
  );

  // CTRL.SOFT_RESET in W leaves, from W+1: state = ENTRY with entry set, timers
  // stopped with count 0, SA and SB cleared, counter 0, event register, sticky
  // bits and sticky EXT 0, both FIFOs empty (SC-WIN-03, Architecture §6.2, Impl spec §4.15, §6 T6)
  ast_3712_soft_reset_fifos_empty: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_c_srst)) -> (fa_space_o && !fb_ne_o)
  );

  // After SOFT_RESET, a STATUS read in W+1 shows state = ENTRY (SC-WIN-03, Architecture §6.2, Impl spec
  // §4.15, §6 T6)
  ast_3712_soft_reset_state_entry: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_status && fv_out2 && $past(fv_c_srst, 2)) -> (rdata_o[4:0] == $past(fv_seq_cfg[4:0], 2))
  );

  // (IS_MASTER = 1) after SOFT_RESET, mstate_o = ENTRY[2:0] (SC-WIN-03, Architecture §6.2, Impl spec
  // §4.15, §6 T6)
  ast_3712_soft_reset_mstate_entry: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER != 0 && fv_out1 && $past(fv_c_srst)) -> (mstate_o == $past(fv_seq_cfg[2:0]))
  );

  // After SOFT_RESET, debug 0x08 shows entry = 1, sticky bits 0, FIFO A empty (SC-WIN-03, Architecture
  // §6.2, Impl spec §4.15, §6 T6)
  ast_3712_soft_reset_dbg_entry_sticky: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_ent && fv_out2 && $past(fv_c_srst, 2)) -> (rdata_o == 16'h0001)
  );

  // After SOFT_RESET, counter, timer counts, SA, SB and event register read 0 (SC-WIN-03, Architecture
  // §6.2, Impl spec §4.15, §6 T6)
  ast_3712_soft_reset_datapath_zero: assert property(
    @(posedge clk) disable iff (!rst_n)
      ((fv_rd_cnt || fv_rd_t1 || fv_rd_t2 || fv_rd_sa || fv_rd_sb || fv_rd_evr) &&
       fv_out2 && $past(fv_c_srst, 2)) -> (rdata_o == 16'd0)
  );

  // CTRL.SOFT_RESET does not change the error flags, the notify flags, the mailbox
  // or FBNEW (SC-WIN-03, SC-FB-03, Impl spec §4.15)
  ast_3713_soft_reset_keeps_flags: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_c_srst && !fv_c_clr && fv_err_set == 3'd0 &&
                        fv_ntf_set == 3'd0 && !fv_ntf_ack_any)) ->
        (err_o == $past(err_o) && ntf_o == $past(ntf_o))
  );

  // SOFT_RESET keeps the mailbox (SC-WIN-03, SC-FB-03, Impl spec §4.15)
  ast_3713_soft_reset_keeps_mailbox: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_mb && fv_out2 && $past(fv_c_srst, 2)) -> (rdata_o == {12'd0, $past(fv_mb, 2)})
  );

  // CTRL.SOFT_RESET, FLUSH_A and FLUSH_B override every other update of their clock
  // W to the items they clear (D-SC-11, SC-WIN-04, Impl spec §4.15)
  ast_3714_flush_a_overrides: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_c_fla || fv_c_srst)) -> fa_space_o
  );

  // After FLUSH_A or SOFT_RESET, LEVELS shows FIFO A count 0 (D-SC-11, SC-WIN-04, Impl spec §4.15)
  ast_3714_flush_a_count_zero: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_lv && fv_out2 && $past(fv_c_fla || fv_c_srst, 2)) -> (rdata_o[3:0] == 4'd0)
  );

  // FLUSH_B or SOFT_RESET empties FIFO B, also with a FIFO B write in W (D-SC-11, SC-WIN-04, Impl spec §4.15)
  ast_3714_flush_b_overrides: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_c_flb || fv_c_srst)) -> !fb_ne_o
  );

  // SOFT_RESET overrides a pin action of its clock (D-SC-11, SC-WIN-04, Impl spec §4.15)
  ast_3714_soft_reset_overrides_outputs: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_c_srst)) -> (q_o == fv_q && qoe_o == fv_qoe)
  );

  // Next-state integrity: in each running clock with no preemption, the next state
  // is T if the tested condition C[COND] is true, else F (Architecture §4.1, §4.2, SC-01, SC-SEQ-02)
  ast_3715_next_state: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_status && fv_out2 && $past(fv_plain_step, 2)) -> (rdata_o[4:0] == $past(fv_tf, 2))
  );

  // (IS_MASTER = 1) the same, seen on mstate_o in every clock (Architecture §4.1, §4.2, SC-01, SC-SEQ-02)
  ast_3715_next_state_mstate: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER != 0 && fv_out1 && $past(fv_plain_step)) -> (mstate_o == $past(fv_tf[2:0]))
  );

  // Condition integrity: C0-C31 follow the sources of the condition table, from
  // values before the current state's entry actions take effect; checked for a
  // symbolic condition fv_cidx (Architecture §4.2, §4.3, SC-SEQ-03)
  ast_3716_condition: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_status && fv_out2 && $past(fv_plain_step && fv_instr[31:27] == fv_cidx, 2)) ->
        (rdata_o[4:0] == $past(fv_cond[fv_cidx] ? fv_instr[26:22] : fv_instr[21:17], 2))
  );

  // Preemption: PRE0 wins, else PRE1, else the branch; an entry hits only when
  // enabled, when ALWAYS is set or the state has PE, and when its event is present;
  // the vector state is entered with entry set (Architecture §4.2, SC-SEQ-02, SC-PRE-01)
  ast_3717_pre0_wins: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_status && fv_out2 && $past(fv_hit0 && !fv_c_srst, 2)) ->
        (rdata_o[4:0] == $past(fv_pre0[8:4], 2))
  );

  // PRE1 hits when PRE0 does not: the next state is PRE1.VECTOR (Architecture §4.2, SC-SEQ-02, SC-PRE-01)
  ast_3717_pre1_second: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_status && fv_out2 && $past(!fv_hit0 && fv_hit1 && !fv_c_srst, 2)) ->
        (rdata_o[4:0] == $past(fv_pre1[8:4], 2))
  );

  // The vector state is entered with entry set (Architecture §4.2, SC-SEQ-02, SC-PRE-01)
  ast_3717_pre_entry_set: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_ent && fv_out2 && $past((fv_hit0 || fv_hit1) && !fv_c_srst, 2)) -> rdata_o[0]
  );

  // A preemption does not cancel the current clock's actions and does not consume a
  // sticky condition (SC-PRE-01)
  ast_3718_pre_keeps_actions: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_fire && (fv_hit0 || fv_hit1))) ->
        (q_o == fv_q && qoe_o == fv_qoe)
  );

  // A preemption leaves the sticky bits and sticky EXT (SC-PRE-01)
  ast_3718_pre_keeps_sticky: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_ent && fv_out2 && $past((fv_hit0 || fv_hit1) && !fv_c_srst, 2)) ->
        (rdata_o[5:1] == $past({fv_ext_st, fv_sticky}))
  );

  // DISP: in a state whose DISP fires, the next state is T OR the selected field
  // (source SB, FBNEW, FIFO A head data or IN_R; base; width 2 or 3; bits above 15
  // read 0) (Architecture §4.9, SC-DSP-01, SC-DSP-02)
  ast_3719_disp_next_state: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_status && fv_out2 &&
       $past(fv_disp && !fv_hit0 && !fv_hit1 && !fv_c_srst, 2)) ->
        (rdata_o[4:0] == $past(fv_tf | fv_disp_field, 2))
  );

  // While halted (no STEP clock), the state and the entry flag hold (SC-02, Impl spec §5)
  ast_3721_halted_state_holds: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_status && fv_out2 && $past(!fv_running && !fv_c_srst, 2)) ->
        (rdata_o[4:0] == $past(fv_state, 2))
  );

  // While halted, the entry flag holds (SC-02, Impl spec §5)
  ast_3721_halted_entry_holds: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_ent && fv_out2 && $past(!fv_running && !fv_c_srst, 2)) ->
        (rdata_o[0] == $past(fv_entry, 2))
  );

  // (IS_MASTER = 1) while halted, mstate_o holds (SC-02, Impl spec §5)
  ast_3721_halted_mstate_holds: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER != 0 && fv_out1 && $past(!fv_running && !fv_c_srst)) -> (mstate_o == $past(mstate_o))
  );

  // While halted, the datapath keeps operating on its configuration (timers, armed
  // shifters, counter events, FIFO pops by stream reload, outputs following SA or
  // AUX) (SC-02, Architecture §4.2, Impl spec §5)
  ast_3722_halted_timers_run: assert property(
    @(posedge clk) disable iff (!rst_n)
      ((fv_rd_t1 || fv_rd_t2) && fv_out1 && $past(!fv_running)) ->
        (rdata_o == (fv_rd_t1 ? $past(fv_t1_cnt[15:0]) : $past(fv_t2_cnt)))
  );

  // While halted, SA, SB, counter and FIFO A head read as modelled (SC-02, Architecture §4.2, Impl spec §5)
  ast_3722_halted_shifters_counter: assert property(
    @(posedge clk) disable iff (!rst_n)
      ((fv_rd_sa || fv_rd_sb || fv_rd_cnt || fv_rd_fah) && fv_out1 && $past(!fv_running)) ->
        (rdata_o == (fv_rd_sa ? $past(fv_sa_sr) : fv_rd_sb ? $past(fv_sb_sr) :
                     fv_rd_cnt ? $past(fv_cnt) : $past(fv_fa_head)))
  );

  // While halted, outputs following SA or AUX keep changing (SC-02, Architecture §4.2, Impl spec §5)
  ast_3722_halted_outputs_follow: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(!fv_running)) -> (q_o == fv_q && qoe_o == fv_qoe)
  );

  // (IS_MASTER = 1) in a state 16-23 the instruction executed is p_lo_i, in 24-31
  // p_hi_i, in 0-15 the own row (SC-PRG-03, SC-PRG-05, Architecture §4.10)
  ast_3723_master_partner_fetch: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER != 0 && fv_rd_status && fv_out2 && $past(fv_plain_step && fv_state[4], 2)) ->
        (rdata_o[4:0] == $past(fv_tf, 2))
  );

  // (IS_MASTER = 1) the same, seen on mstate_o (SC-PRG-03, SC-PRG-05, Architecture §4.10)
  ast_3723_master_partner_fetch_mstate: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER != 0 && fv_out1 && $past(fv_plain_step && fv_state[4])) ->
        (mstate_o == $past(fv_tf[2:0]))
  );

  // (IS_MASTER = 0) with m_split_i = 24/8, the instruction executed is the own row of
  // states 8-15 (the upper half), whatever own state bit 3 is (SC-PRG-03, Architecture §4.10)
  ast_3724_partner_24_upper_half: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER == 0 && fv_rd_status && fv_out2 && $past(fv_plain_step && m_split_i == 2'd1, 2)) ->
        (rdata_o[4:0] == $past(fv_tf, 2))
  );

  // The two micro-ops of an entry clock act together; on a shared resource the order
  // is SA: LOAD > STOP > STEP; SB: ARM > PUSH > STOP > STEP; CNT: LDP > LDF > LDB >
  // (INC, DEC), also against hardware events (SC-ACT-03, Architecture §4.2)
  ast_3725_cnt_priority: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_cnt && fv_out2 && $past(fv_cnt_conflict && !fv_c_srst, 2)) -> (rdata_o == $past(fv_cnt))
  );

  // SA: LOAD > STOP > STEP, also against the shift event (SC-ACT-03, Architecture §4.2)
  ast_3725_sa_priority: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_sa && fv_out2 && $past(fv_sa_conflict && !fv_c_srst, 2)) -> (rdata_o == $past(fv_sa_sr))
  );

  // SB: ARM > PUSH > STOP > STEP, also against the capture event (SC-ACT-03, Architecture §4.2)
  ast_3725_sb_priority: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_sb && fv_out2 && $past(fv_sb_conflict && !fv_c_srst, 2)) -> (rdata_o == $past(fv_sb_sr))
  );

  // FIFO A data integrity: words reach SA, CNT.LDF and the FIFO A head (debug,
  // DISP, TXNE, TXTAG) in push order, with tag 0 / 1 (SC-FA-01..04, Architecture §4.6)
  ast_3801_fa_head_data: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_fah && fv_out1) -> (rdata_o == $past(fv_fa_head))
  );

  // FIFO A head tag (debug 0x08 bit 6) (SC-FA-01..04, Architecture §4.6)
  ast_3801_fa_head_tag: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_ent && fv_out1) -> (rdata_o[6] == $past(fv_fa_head_tag))
  );

  // The word popped by SA.LOAD or a stream reload is in the SA register (SC-FA-01..04, Architecture §4.6)
  ast_3801_fa_word_to_sa: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_sa && fv_out2 && $past(fv_fa_pop && (fv_uop[U_SA_LOAD] || fv_sa_reload) && !fv_c_srst, 2)) ->
        (rdata_o == $past(fv_sa_sr))
  );

  // The word popped by CNT.LDF is in the counter (SC-FA-01..04, Architecture §4.6)
  ast_3801_fa_word_to_counter: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_cnt && fv_out2 && $past(fv_uop[U_CNT_LDF] && !fv_uop[U_CNT_LDP] && !fv_c_srst, 2)) ->
        (rdata_o == $past(fv_cnt))
  );

  // FIFO B data integrity: reads of 0x06 return the words in the order they were
  // written, each with its tag shown in LEVELS[8] before its pop (SC-FB-01, SC-FB-04)
  ast_3809_fb_data_order: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_fb && fv_out1) -> (rdata_o == $past(fv_fb_head))
  );

  // LEVELS[8] shows the head tag before its pop (SC-FB-01, SC-FB-04)
  ast_3809_fb_head_tag: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_lv && fv_out1) -> (rdata_o[8] == $past(fv_fb_head_tag))
  );

  // FIFO A pops at most one word per clock; several consumers are taken in the order
  // SA (load or reload), SA.SKIP, CNT.LDF and all read the same head word
  // (O-02, SC-FA-03, Impl spec §6 T4)
  ast_3803_one_pop_per_clock: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_lv && fv_out2 &&
       $past(fv_fa_consumers != 2'd0 && !fv_fa_push && !fv_c_fla && !fv_c_srst, 2)) ->
        (rdata_o[3:0] == {1'b0, $past(fv_fa_cnt, 2) - 3'd1})
  );

  // A MARK writes a tagged FIFO B word (tag 1) with the current state number in bits
  // 4:0 and 0 in bits 15:5 (SC-FB-02, Architecture §4.5, §6.6)
  ast_3807_mark_word: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_fb && fv_out1 && $past(fv_fb_head_kind == FB_KIND_MARK)) ->
        (rdata_o[15:5] == 11'd0 && rdata_o == $past(fv_fb_head))
  );

  // A MARK word is tagged (LEVELS[8] = 1) (SC-FB-02, Architecture §4.5, §6.6)
  ast_3807_mark_tag: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_lv && fv_out1 && $past(fv_fb_head_kind == FB_KIND_MARK)) -> rdata_o[8]
  );

  // A CAP writes an untagged FIFO B word with the counter value of the start of its
  // clock (SC-CNT-02, Architecture §4.5)
  ast_3808_cap_word: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_fb && fv_out1 && $past(fv_fb_head_kind == FB_KIND_CAP)) -> (rdata_o == $past(fv_fb_head))
  );

  // A CAP word is untagged (LEVELS[8] = 0) (SC-CNT-02, Architecture §4.5)
  ast_3808_cap_tag: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_lv && fv_out1 && $past(fv_fb_head_kind == FB_KIND_CAP)) -> !rdata_o[8]
  );

  // Event unit k is set for its MODE (level: IN[PIN]; rise, fall or either edge: IN[PIN]
  // against IN_R[PIN]) and, with QEN, only while IN[QPIN] = QLVL (SC-EVU-01, Architecture §4.6)
  ast_3812_event_units: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_evr && fv_out2 && $past(!fv_c_srst, 2)) -> (rdata_o[3:0] == $past(fv_e, 2))
  );

  // The event register captures E0-E3, T1P, T1C, T2P, T2C and ERR (an error raised in
  // that clock) in every clock, running or halted (SC-EVU-02, SC-STS-01)
  ast_3813_event_register: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_evr && fv_out2 && $past(!fv_c_srst, 2)) ->
        (rdata_o[8:4] == $past({fv_err_set != 3'd0, fv_t2_mc, fv_t2_mp, fv_t1_mc, fv_t1_mp}, 2))
  );

  // Sticky bit k is set by event k and cleared by a taken branch that tested C[k] true
  // (running clock only) or by CLR.Ek; a clear wins (SC-EVU-03, SC-SEQ-04, D-SC-17, Architecture §4.2)
  ast_3814_sticky_bits: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_ent && fv_out1) -> (rdata_o[4:1] == $past(fv_sticky))
  );

  // Sticky EXT is set by the EXT level and cleared by a taken branch that tested EXT
  // true (running clock only) or by CLR.EXT; a clear wins (SC-EXT-02, SC-SEQ-04, D-SC-17)
  ast_3816_sticky_ext: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_ent && fv_out1) -> (rdata_o[5] == $past(fv_ext_st))
  );

  // MATCH (C12) is true exactly when ((SB XOR MATCH_VAL) AND MATCH_MASK) = 0 (SC-MAT-01,
  // Architecture §4.6 matcher): observed in the branch of a state testing C12
  ast_3817_match_condition: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_status && fv_out2 && $past(fv_plain_step && fv_instr[31:27] == 5'd12, 2)) ->
        (rdata_o[4:0] == $past(fv_cond[12] ? fv_instr[26:22] : fv_instr[21:17], 2))
  );

  // A running timer counts from RLD to PER, one step per tick, so a free-running
  // period is PER + 1 ticks; P at the end of a period, C at count = CMP (SC-TMR-01)
  ast_3818_timer_count: assert property(
    @(posedge clk) disable iff (!rst_n)
      ((fv_rd_t1 || fv_rd_t2) && fv_out1 && $past(fv_rd_t1 ? fv_t1_run : fv_t2_run)) ->
        (rdata_o == (fv_rd_t1 ? $past(fv_t1_cnt[15:0]) : $past(fv_t2_cnt)))
  );

  // P and C of both timers reach the event register (SC-TMR-01)
  ast_3818_timer_p_c_events: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_evr && fv_out2 && $past(!fv_c_srst, 2)) ->
        (rdata_o[7:4] == $past({fv_t2_mc, fv_t2_mp, fv_t1_mc, fv_t1_mp}, 2))
  );

  // A timer with PSC = 0 steps every clock, with PSC = 1, 2, 3 only in clocks with
  // tick_i[0], tick_i[1], tick_i[2] (SC-TMR-01, SYS-03, Architecture §4.11 T1_CTL)
  ast_3819_t1_no_step_without_tick: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_t1 && fv_out2 && $past(fv_t1_run && !fv_t1_tick && !fv_t1_restart && !fv_c_srst, 2)) ->
        (rdata_o == $past(fv_t1_cnt[15:0], 2))
  );

  // T2 does not step in a clock without its tick (SC-TMR-01, SYS-03, Architecture §4.11 T1_CTL)
  ast_3819_t2_no_step_without_tick: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_t2 && fv_out2 && $past(fv_t2_run && !fv_t2_tick && !fv_t2_restart && !fv_c_srst, 2)) ->
        (rdata_o == $past(fv_t2_cnt, 2))
  );

  // T1 steps by one in a clock with its tick (below P, not stopped) (SC-TMR-01, SYS-03, Architecture §4.11
  // T1_CTL)
  ast_3819_t1_step_on_tick: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_t1 && fv_out2 &&
       $past(fv_t1_run && fv_t1_tick && !fv_t1_mp && !fv_t1_restart && !fv_c_srst, 2) &&
       $past(fv_t1_run)) ->
        (rdata_o == $past(fv_t1_cnt[15:0], 2) + 16'd1)
  );

  // Tk.GO or an enabled restart event (E0-E3, the other timer's P or C) loads the
  // count with RLD, starts the timer and sets the wave low; the T1 fraction state is
  // kept (SC-TMR-01, Architecture §4.6 timers)
  ast_3820_t1_restart: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_t1 && fv_out2 && $past(fv_t1_restart && !fv_c_srst, 2)) ->
        (rdata_o == {12'd0, $past(fv_t1_ctl[3:0], 2)})
  );

  // T2.GO or an enabled restart event loads T2 with RLD (SC-TMR-01, Architecture §4.6 timers)
  ast_3820_t2_restart: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_t2 && fv_out2 && $past(fv_t2_restart && !fv_c_srst, 2)) ->
        (rdata_o == {12'd0, $past(fv_t2_ctl[3:0], 2)})
  );

  // A timer stops on Tk.STOP, at P when ONESHOT, and when GATE and the counter
  // reaches 0: a stopped timer's count holds (SC-TMR-01, Architecture §4.6 timers)
  ast_3821_t1_stopped_holds: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_t1 && fv_out2 && $past(!fv_t1_run && !fv_t1_restart && !fv_c_srst, 2)) ->
        (rdata_o == $past(fv_t1_cnt[15:0], 2))
  );

  // A stopped T2 holds its count (SC-TMR-01, Architecture §4.6 timers)
  ast_3821_t2_stopped_holds: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_t2 && fv_out2 && $past(!fv_t2_run && !fv_t2_restart && !fv_c_srst, 2)) ->
        (rdata_o == $past(fv_t2_cnt, 2))
  );

  // T1 with FRAC != 0 lengthens a period by one tick after each carry of its 8-bit
  // fraction accumulator (average period PER + 1 + FRAC/256 ticks), and its count
  // reaches 0x10000 when PER = 0xFFFF with a carry (SC-TMR-03, D-SC-19)
  ast_3823_t1_no_p_at_per_with_carry: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_evr && fv_out2 &&
       $past(fv_t1_run && fv_t1_tick && fv_t1_ext && fv_t1_cnt == {1'b0, fv_t1_per} &&
             !fv_t1_restart && !fv_c_srst, 2)) -> !rdata_o[4]
  );

  // With a carry, T1P comes at count = PER + 1 (SC-TMR-03, D-SC-19)
  ast_3823_t1_p_at_per_plus_1_with_carry: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_evr && fv_out2 &&
       $past(fv_t1_run && fv_t1_tick && fv_t1_ext && fv_t1_cnt == {1'b0, fv_t1_per} + 17'd1 &&
             !fv_c_srst, 2)) -> rdata_o[4]
  );

  // CNT.LDP loads the preset, CNT.LDF loads the FIFO A head (popped) or, with FIFO A
  // empty, keeps the counter and sets FA_EMPTY, CNT.LDB loads SB (SC-CNT-01, Architecture §4.5)
  ast_3824_counter_loads: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_cnt && fv_out2 &&
       $past((fv_uop[U_CNT_LDP] || fv_uop[U_CNT_LDF] || fv_uop[U_CNT_LDB]) && !fv_c_srst, 2)) ->
        (rdata_o == $past(fv_cnt))
  );

  // CNT.LDF with FIFO A empty sets FA_EMPTY (SC-CNT-01, Architecture §4.5)
  ast_3824_ldf_empty_sets_fa_empty: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_uop[U_CNT_LDF] && !fv_uop[U_CNT_LDP] && fv_fa_cnt == 3'd0)) -> err_o
  );

  // The counter decrements or increments by its micro-op or its enabled event (E0-E3,
  // T1P, T2P, SA shift, SB capture), both together cancel, and it wraps or saturates
  // at 0 / 0xFFFF by WRAP (SC-CNT-01, Architecture §4.6 counter)
  ast_3825_counter_inc_dec: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_cnt && fv_out2 &&
       $past(!fv_uop[U_CNT_LDP] && !fv_uop[U_CNT_LDF] && !fv_uop[U_CNT_LDB] && !fv_c_srst, 2)) ->
        (rdata_o == $past(fv_cnt))
  );

  // SB data integrity: each capture samples IN_R[PIN .. PIN + LANES - 1]; MSB first new
  // bits enter at the bottom, LSB first at the top of the N-bit word; complete and
  // partial words are right-aligned (SC-SB-01, Architecture §4.6 SB)
  ast_3829_sb_capture: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_sb && fv_out2 && $past(fv_sb_captured && !fv_c_srst, 2)) -> (rdata_o == $past(fv_sb_sr))
  );

  // SB captures on its event while armed or on SB.STEP; after N bits it sets SBD and
  // disarms, or with STREAM pushes the word to FIFO B and continues (SC-SB-01, Architecture §4.6 SB)
  ast_3830_sb_stream_push: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_sb_push && !fv_c_flb && !fv_c_srst)) -> fb_ne_o
  );

  // SBD (C9) follows SB done in the branch of a state testing it (SC-SB-01, Architecture §4.6 SB)
  ast_3830_sbd_condition: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_status && fv_out2 && $past(fv_plain_step && fv_instr[31:27] == 5'd9, 2)) ->
        (rdata_o[4:0] == $past(fv_sb_done ? fv_instr[26:22] : fv_instr[21:17], 2))
  );

  // SB.PUSH writes the partial word right-aligned to FIFO B and clears SB (no write if
  // SB is empty); after more than N captures without a push, the bit count stays at N
  // (Architecture §4.5, D-SC-16)
  ast_3831_sb_push_word: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_fb && fv_out1 && $past(fv_fb_head_kind == FB_KIND_SB)) -> (rdata_o == $past(fv_fb_head))
  );

  // SB.PUSH clears SB (Architecture §4.5, D-SC-16)
  ast_3831_sb_push_clears: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_sb && fv_out2 && $past(fv_uop[U_SB_PUSH] && !fv_uop[U_SB_ARM], 2)) -> (rdata_o == 16'd0)
  );

  // ---------------------------------------------------------------------------
  // q_o
  // ---------------------------------------------------------------------------

  // q_o = 0 from reset until the clock after the first accepted CTRL.SOFT_RESET
  // (Impl spec §4.15, D-SC-15, VER-06)
  ast_3302_q_zero_until_soft_reset: assert property(
    @(posedge clk)
      (!rst_n || !fv_srst_seen) -> (q_o == 6'd0)
  );

  // Pin actions and micro-ops fire only in entry clocks: once per entry, not while
  // the state waits on itself, not while halted (Architecture §4.2, SC-ACT-01, SC-02).
  // With every output on a fixed value and no INV change, a clock without an action
  // leaves q_o and qoe_o
  ast_3720_no_action_outside_entry: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(!fv_fire && !fv_c_srst && fv_all_val_mode &&
                        fv_out_inv == fv_out_inv_q)) ->
        (q_o == $past(q_o) && qoe_o == $past(qoe_o))
  );

  // Timer wave: high at its C event, low at its P event and on a restart; AUX CLKk =
  // wave AND NOT (GATE AND counter = 0) (Architecture §4.6 timers, SC-TMR-01, SC-TMR-02)
  ast_3822_timer_wave_on_output: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_out_aux_clk != 6'd0)) -> (q_o == fv_q)
  );

  // A state's pin action is on q_o one clock after the state is entered (G-04,
  // Architecture §2 latency contract, Impl spec §6 T1)
  ast_3901_pin_action_one_clock: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_code != 18'd0 && !fv_c_srst)) -> (q_o == $past(fv_q_n))
  );

  // Pin code values: 1 drives logical 0, 2 drives 1, 4 toggles the logical value, 5
  // follows the SA lane LANE, 6 follows the AUX source, 7 returns to the initial source
  // with value IDLE; 3 keeps the value; q = logical value XOR INV (Architecture §4.4, §4.7, SC-OUT-01).
  // Checked after the first SOFT_RESET: before it q is held at 0 (Impl spec v1.1 §4.13, D-SC-21)
  ast_3902_code1_drive_0: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_k_ok && fv_out1 && $past(fv_code_k == 3'd1 && !fv_c_srst && fv_srst_seen)) -> (q_o[fv_k] == $past(fv_out_inv[fv_k]))
  );

  // Code 2 drives logical 1: q = NOT INV (Architecture §4.4, §4.7, SC-OUT-01)
  ast_3902_code2_drive_1: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_k_ok && fv_out1 && $past(fv_code_k == 3'd2 && !fv_c_srst && fv_srst_seen)) -> (q_o[fv_k] == !$past(fv_out_inv[fv_k]))
  );

  // Code 4 toggles the output, after the first SOFT_RESET (Architecture §4.4, §4.7, SC-OUT-01, D-SC-21)
  ast_3902_code4_toggle: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_k_ok && fv_out1 && $past(fv_code_k == 3'd4 && !fv_c_srst && fv_srst_seen)) -> (q_o[fv_k] == !$past(q_o[fv_k]))
  );

  // Any code: the output takes the modelled value one clock later (Architecture §4.4, §4.7, SC-OUT-01)
  ast_3902_code_value: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_k_ok && fv_out1 && $past(fv_code_k != 3'd0 && !fv_c_srst)) -> (q_o[fv_k] == $past(fv_q_n[fv_k]))
  );

  // OSEL 6 applies the pin code to O0 .. O(min(LANES, 6) - 1) only (Architecture §4.4, SC-ACT-02)
  ast_3904_osel6_lane_group: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_fire && fv_instr[15:13] == 3'd6 && !fv_c_srst)) ->
        (q_o == fv_q && qoe_o == fv_qoe)
  );

  // OSEL 7: POP 1-5 gives each output its code from PAT1-PAT5 (code 0 leaves it
  // alone), POP 6 releases all six, POP 7 returns all six to idle; all six change on
  // the same edge (Architecture §4.4, SC-ACT-02, SC-OUT-04)
  ast_3905_osel7_patterns: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_fire && fv_instr[15:13] == 3'd7 && !fv_c_srst)) ->
        (q_o == fv_q && qoe_o == fv_qoe)
  );

  // An output in SA mode changes with its SA lane in every clock (running or halted),
  // on the same edge as the lane (SC-OUT-01, Architecture §3 pins per clock)
  ast_3906_sa_mode_follows_lane: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_k_ok && fv_out1 && $past(fv_out_sa_mode[fv_k] && fv_code_k == 3'd0 && !fv_c_srst)) ->
        (q_o[fv_k] == fv_q[fv_k])
  );

  // AUX source integrity: CLK1, CLK2, SA lane 0 XOR CLK1, NPART, SB last sample,
  // IN_R[EVU0.PIN], IN_R[EVU1.PIN], 0 (SC-OUT-02, Architecture §4.7)
  ast_3907_aux_sources: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_k_ok && fv_out1 && $past(fv_out_aux_mode[fv_k] && fv_code_k == 3'd0 && !fv_c_srst)) ->
        (q_o[fv_k] == fv_q[fv_k])
  );

  // An output with AUX = NPART shows the inverse of the logical value of output
  // k XOR 1 of the same clock, changing on the same edge (SC-OUT-03, Architecture §4.7, D-SC-20).
  // q_o was loaded with q_n = val ^ INV using the INV of the previous clock (Impl spec
  // §4.13), so the logical values are taken with that INV (fv_out_inv_q). Checked after the
  // first SOFT_RESET: before it q is held at 0 (Impl spec v1.1 §4.13, D-SC-21)
  ast_3908_npart_inverse: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_k_ok && fv_out1 && $past(fv_out_npart[fv_k] && !fv_out_npart[fv_kp] && !fv_c_srst && fv_srst_seen) &&
       fv_out_npart[fv_k] && !fv_out_npart[fv_kp]) ->
        ((q_o[fv_k] ^ fv_out_inv_q[fv_k]) == !(q_o[fv_kp] ^ fv_out_inv_q[fv_kp]))
  );

  // CTRL.SOFT_RESET sets every output to its initial source (IDLE, SA, AUX or Z with
  // value IDLE) from W+1, q_o and qoe_o accordingly (SC-OUT-06, SC-WIN-03, Impl spec §4.15, §6 T6)
  ast_3910_soft_reset_outputs: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_c_srst)) -> (q_o == fv_q && qoe_o == fv_qoe)
  );

  // Event latency: a pin change on in_i that is an event of a state waiting on it
  // reaches q_o through the successor's pin action 3 clocks later (event register,
  // state, output register) (G-04, Requirements §12, Pin_layer spec §6 T1)
  ast_3914_event_latency: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out3 && $past(fv_ev_wait_hit, 3) && $past(fv_plain_step, 2) && $past(fv_plain_step, 1) &&
       $past(fv_code != 18'd0)) ->
        (q_o == $past(fv_q_n))
  );

  // Timer latency: T1 reaching PER leads to the pin action of the state waiting on
  // T1P on q_o 3 clocks later; an output following the timer wave changes 2 clocks
  // after the count reaches CMP or PER (Requirements §12)
  ast_3915_timer_p_latency: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out3 && $past(fv_tmr_wait_hit, 3) && $past(fv_plain_step, 2) && $past(fv_plain_step, 1) &&
       $past(fv_code != 18'd0)) ->
        (q_o == $past(fv_q_n))
  );

  // An output following the timer wave changes 2 clocks after the count reaches CMP or PER (Requirements §12)
  ast_3915_timer_wave_latency: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out2 && $past((fv_t1_mc || fv_t1_mp || fv_t2_mc || fv_t2_mp) &&
                        fv_out_aux_clk != 6'd0 && !fv_c_srst, 2) && $past(!fv_c_srst)) ->
        (q_o == fv_q)
  );

  // Micro-op latency: an output following SA changes 2 clocks after the clock in
  // which an SA micro-op fires (Requirements §12)
  ast_3917_sa_uop_latency: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out2 && $past((fv_uop[U_SA_LOAD] || fv_uop[U_SA_STEP] || fv_uop[U_SA_STOP]) &&
                        fv_out_sa_mode != 6'd0 && !fv_c_srst, 2) && $past(!fv_c_srst)) ->
        (q_o == fv_q)
  );

  // SA.LOAD arms SA and loads the FIFO A head if there is one; armed SA shifts on its
  // event (first event ignored with SKIP1); after N bits it reloads with STREAM, else
  // empties and disarms; SA.STOP empties and disarms (SC-SA-01, Architecture §4.5, §4.6 SA)
  ast_3827_sa_sequence_on_output: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_out_sa_mode != 6'd0 && (fv_sa_armed || fv_uop[U_SA_LOAD]))) ->
        (q_o == fv_q && qoe_o == fv_qoe)
  );

  // The SA register reads as modelled (debug 0x0C) (SC-SA-01, Architecture §4.5, §4.6 SA)
  ast_3827_sa_sequence_register: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_sa && fv_out1) -> (rdata_o == $past(fv_sa_sr))
  );

  // While SA is empty its lanes show the underrun value: 0, 1, or the last lane group
  // (hold); UDF = 3 shows 1 (SC-SA-02, Impl spec §8.1 P-5, Architecture §4.6 SA)
  ast_3828_sa_underrun_on_output: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_out_sa_mode != 6'd0 && !fv_sa_valid)) -> (q_o == fv_q)
  );

  // (IS_MASTER = 1) the taps show the underrun value while SA is empty (SC-SA-02, Impl spec §8.1 P-5,
  // Architecture §4.6 SA), after the first SOFT_RESET (taps held at 0 before it, D-SC-21)
  ast_3828_sa_underrun_on_taps: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER != 0 && fv_out1 && $past(!fv_sa_valid && !fv_c_srst && fv_srst_seen)) -> (tap_o == $past(fv_sa_lane[7:0]))
  );

  // ---------------------------------------------------------------------------
  // qoe_o
  // ---------------------------------------------------------------------------

  // qoe_o = 0 from reset until the clock after the first accepted CTRL.SOFT_RESET
  // (Impl spec §4.15, D-SC-15, VER-06)
  ast_3303_qoe_zero_until_soft_reset: assert property(
    @(posedge clk)
      (!rst_n || !fv_srst_seen) -> (qoe_o == 6'd0)
  );

  // Pin code drive enables: 1, 2, 4, 5 and 6 drive, 3 releases, 7 drives unless the
  // initial source is Z (Architecture §4.4, SC-OUT-01). The driving codes are checked after
  // the first SOFT_RESET: before it qoe is held at 0 (Impl spec v1.1 §4.13, D-SC-21)
  ast_3903_drive_codes: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_k_ok && fv_out1 && $past((fv_code_k == 3'd1 || fv_code_k == 3'd2 || fv_code_k == 3'd4 ||
                                    fv_code_k == 3'd6) && !fv_c_srst && fv_srst_seen)) -> qoe_o[fv_k]
  );

  // Code 3 releases the output (Architecture §4.4, SC-OUT-01)
  ast_3903_release_code: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_k_ok && fv_out1 && $past(fv_code_k == 3'd3 && !fv_c_srst)) -> !qoe_o[fv_k]
  );

  // Code 7 drives unless the initial source is Z, after the first SOFT_RESET (Architecture §4.4, SC-OUT-01, D-SC-21).
  // Excluded: INIT = SA with OE_LANE in the code's clock (code 7 sets mode = INIT, so qoe comes
  // from SA lane LANE + 1; checked by 3909). The configuration of the code's clock counts: qoe
  // is registered from it
  ast_3903_idle_code: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_k_ok && fv_out1 && $past(fv_code_k == 3'd7 && !fv_c_srst && fv_srst_seen &&
                    !(fv_out[fv_k][6:5] == 2'd1 && fv_out[fv_k][10]))) ->
        (qoe_o[fv_k] == !$past(fv_out_init_z[fv_k]))
  );

  // Code 5 drives (without OE_LANE in the code's clock), after the first SOFT_RESET (Architecture §4.4,
  // SC-OUT-01, D-SC-21)
  ast_3903_sa_code_drives: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_k_ok && fv_out1 && $past(fv_code_k == 3'd5 && !fv_c_srst && fv_srst_seen && !fv_out[fv_k][10])) -> qoe_o[fv_k]
  );

  // An output in SA mode with OE_LANE takes its drive enable from SA lane LANE + 1 in
  // every clock (SC-OUT-01, Architecture §4.7)
  ast_3909_oe_lane: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_k_ok && fv_out1 && $past(!fv_c_srst) && fv_out_oe_lane[fv_k]) -> (qoe_o[fv_k] == fv_qoe[fv_k])
  );

  // ---------------------------------------------------------------------------
  // tap_o
  // ---------------------------------------------------------------------------

  // SA data integrity: LSB first, lane j shows word bit j; MSB first, lane j shows bit
  // N - 1 - j; each shift moves LANES bits; a word shows bits N-1..0 only. Checked on
  // tap_o (all 8 lanes, IS_MASTER = 1) and on q_o (outputs in SA mode) (SC-SA-02, Architecture §4.6 SA).
  // tap_o is checked after the first SOFT_RESET: before it the taps are held at 0 (D-SC-21)
  ast_3826_sa_lanes_on_taps: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER != 0 && fv_out1 && $past(fv_sa_valid && !fv_c_srst && fv_srst_seen)) -> (tap_o == $past(fv_sa_lane[7:0]))
  );

  // Outputs in SA mode show their lane (SC-SA-02, Architecture §4.6 SA)
  ast_3826_sa_lanes_on_outputs: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_out_sa_mode != 6'd0 && fv_sa_valid)) -> (q_o == fv_q)
  );

  // (IS_MASTER = 1) tap_o[j] = SA lane j (j = 0-7), changing on the same edge as the
  // outputs (SC-SA-03, SC-OUT-05)
  ast_3911_taps_are_sa_lanes: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER != 0) -> (tap_o == fv_tap)
  );

  // (IS_MASTER = 1) CTRL.SOFT_RESET clears tap_o and sets tap_oe_o = (OUT5.INIT != Z), the same
  // value as qoe_o[5], at the edge ending W (Impl spec v1.1 §4.15, D-SC-22, KAN-33)
  ast_3913_soft_reset_clears_taps: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER != 0 && fv_out1 && $past(fv_c_srst)) ->
        (tap_o == 8'd0 && tap_oe_o == $past(!fv_out_init_z[5]))
  );

  // ---------------------------------------------------------------------------
  // fa_space_o
  // ---------------------------------------------------------------------------

  // fa_space_o = 1 exactly when the FIFO A count is below 4 (SYS-05, SB-02, Impl spec §3)
  ast_3617_fa_space: assert property(
    @(posedge clk) disable iff (!rst_n)
      fa_space_o == (fv_fa_cnt < 3'd4)
  );

  // A push accepted with count 4 at the start of W is dropped and sets FA_OVR, also
  // if a pop happens in W (SC-FA-02, SC-FA-05, Architecture §4.6 errors)
  ast_3802_full_push_sets_fa_ovr: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_fa_ovr_set)) -> err_o
  );

  // The dropped push leaves FIFO A full (SC-FA-02, SC-FA-05, Architecture §4.6 errors)
  ast_3802_full_push_dropped: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_fa_ovr_set && !fv_fa_pop && !fv_c_fla && !fv_c_srst)) -> !fa_space_o
  );

  // Dropped even if a pop in W frees a slot (SC-FA-02, SC-FA-05, Architecture §4.6 errors)
  ast_3802_full_push_dropped_with_pop: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_fa_ovr_set && fv_fa_pop && !fv_c_fla && !fv_c_srst)) -> fa_space_o
  );

  // A bus push and a pop in the same clock both take effect on the FIFO A count (SC-FA-05)
  ast_3804_push_and_pop: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_lv && fv_out2 &&
       $past(fv_fa_push && !fv_fa_ovr_set && fv_fa_pop && !fv_c_fla && !fv_c_srst, 2)) ->
        (rdata_o[3:0] == {1'b0, $past(fv_fa_cnt, 2)})
  );

  // CTRL.FLUSH_A empties FIFO A at the edge ending W, also while running, and changes
  // nothing else (SC-WIN-04, D-SC-11)
  ast_3805_flush_a: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_c_fla)) -> (fa_space_o && fb_ne_o == (fv_fb_cnt != 2'd0) &&
                                       halted_o == fv_halted_eff)
  );

  // ---------------------------------------------------------------------------
  // fb_ne_o
  // ---------------------------------------------------------------------------

  // fb_ne_o = 1 exactly when the FIFO B count is not 0 (SYS-05, SB-02, Impl spec §3)
  ast_3618_fb_ne: assert property(
    @(posedge clk) disable iff (!rst_n)
      fb_ne_o == (fv_fb_cnt != 2'd0)
  );

  // FIFO B writers of one clock are taken in the order SB word, MARK, CAP, each
  // accepted while a slot is free; each one not accepted is dropped and sets FB_OVR
  // (SC-FB-02, Architecture §4.6, Impl spec §6 T5)
  ast_3806_fb_drop_sets_fb_ovr: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_fb_ovr_set)) -> err_o
  );

  // Words written by several writers in one clock are read in writer order (SC-FB-02, Architecture §4.6,
  // Impl spec §6 T5)
  ast_3806_fb_writer_order: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_fb && fv_out1 && $past(fv_fb_multi)) -> (rdata_o == $past(fv_fb_head))
  );

  // FBNEW holds the data of the newest word written to FIFO B, not changed by a pop,
  // FLUSH_B or SOFT_RESET; observed through DISP source FBNEW (SC-FB-03, D-SC-4, Impl spec §6 T5)
  ast_3810_fbnew_via_disp: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_status && fv_out2 &&
       $past(fv_disp && fv_disp_cfg[1:0] == 2'd1 && !fv_hit0 && !fv_hit1 && !fv_c_srst, 2)) ->
        (rdata_o[4:0] == $past(fv_tf | 5'((fv_fbnew >> fv_disp_cfg[5:2]) & (fv_disp_cfg[6] ? 16'h7 : 16'h3)), 2))
  );

  // CTRL.FLUSH_B empties FIFO B at the edge ending W, also while running, and changes
  // nothing else (SC-WIN-04, D-SC-11, Impl spec §6 T5)
  ast_3811_flush_b: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_c_flb)) -> (!fb_ne_o && fa_space_o == (fv_fa_cnt < 3'd4) &&
                                       halted_o == fv_halted_eff)
  );

  // ---------------------------------------------------------------------------
  // ntf_o
  // ---------------------------------------------------------------------------

  // NTFk is set by the NTFk micro-op and cleared only by an accepted NTF ack write
  // with bit k-1 = 1 (k = 1-3) (SC-STS-02, Architecture §6.2): after a set or an
  // ack, ntf_o and the next STATUS read follow the modelled flags
  ast_3612_ntf_set_clear: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_ntf_set != 3'd0 || fv_ntf_ack_any)) -> (ntf_o == (fv_ntf != 3'd0))
  );

  // An NTF flag is not cleared without an ack: set in the previous clock and not acked
  ast_3612_ntf_kept_without_ack: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past((fv_ntf & ~fv_ack) != 3'd0)) -> ntf_o
  );

  // An NTFk set in the same clock as its ack leaves NTFk set (D-SC-12)
  ast_3613_ntf_set_beats_ack: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past((fv_ntf_set & fv_ack) != 3'd0)) -> ntf_o
  );

  // ntf_o = 1 exactly when any of NTF1-NTF3 is set (SC-STS-05, SYS-05, Impl spec §4.14)
  ast_3614_ntf_o_is_any_ntf: assert property(
    @(posedge clk) disable iff (!rst_n)
      ntf_o == (fv_ntf != 3'd0)
  );

  // ---------------------------------------------------------------------------
  // halted_o
  // ---------------------------------------------------------------------------

  // A run (run_i, or an accepted CTRL write with RUN = 1) while halted makes the
  // sub-core run from the next clock, unless a 32/0 hold starts in that clock
  // (SYS-02, Sys_ctrl spec §7.3, Impl spec §3, §6 T1; 32/0 hold: D-SC-8)
  ast_3701_run_from_next_clock: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && !fv_partner_m32 && $past(fv_run_src && !fv_halt_src && fv_halted)) -> !halted_o
  );

  // A halt (halt_i, or an accepted CTRL write with HALT = 1 and RUN = 0) makes the
  // sub-core halted from the next clock (SC-SEQ-05, Impl spec §3 port timing, §6 T1)
  ast_3702_halt_from_next_clock: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(halt_i || (fv_c_halt && !fv_c_run))) -> halted_o
  );

  // A halt source and a run source in the same clock: halted from the next clock
  // (halt sources: halt_i, CTRL.HALT alone, HALT micro-op, breakpoint) (D-SC-9, S-2)
  ast_3703_halt_beats_run: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_halt_src && fv_run_src)) -> halted_o
  );

  // A CTRL write with both HALT and RUN set runs the sub-core (RUN acts after HALT
  // within one write), unless a 32/0 hold starts in the next clock (SC-WIN-02, D-SC-9;
  // 32/0 hold: D-SC-8)
  ast_3704_ctrl_run_beats_halt: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && !fv_partner_m32 && $past(fv_c_halt && fv_c_run && fv_run_src && !fv_halt_src)) ->
        !halted_o
  );

  // The HALT micro-op halts the sub-core from the next clock, and the state update
  // of its clock still happens (SC-SEQ-05, Architecture §4.5)
  ast_3705_halt_uop_halts: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_uop[U_HALT])) -> halted_o
  );

  // The state update of the HALT clock still happens (SC-SEQ-05, Architecture §4.5)
  ast_3705_halt_uop_state_update: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_status && fv_out2 && $past(fv_uop[U_HALT] && !fv_c_srst, 2)) ->
        (rdata_o[4:0] == $past(fv_next, 2))
  );

  // With BP_EN, entering BP_STATE halts the sub-core in BP_STATE with entry set,
  // before its actions fire, and sets STATUS[6] (O-03, SC-SEQ-06, Impl spec §5, §6 T2)
  ast_3706_bp_halts: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_bp_now)) -> halted_o
  );

  // Halted in BP_STATE with STATUS[6] = 1 (O-03, SC-SEQ-06, Impl spec §5, §6 T2)
  ast_3706_bp_state_and_flag: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_status && fv_out2 && $past(fv_bp_now && !fv_c_srst, 2)) ->
        (rdata_o[4:0] == $past(fv_seq_cfg[12:8], 2) && rdata_o[6])
  );

  // Halted with entry set, so the actions have not fired (O-03, SC-SEQ-06, Impl spec §5, §6 T2)
  ast_3706_bp_entry_set: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_ent && fv_out2 && $past(fv_bp_now, 2)) -> rdata_o[0]
  );

  // STEP while halted runs exactly one sequencer clock, in W+1, entry actions
  // included, and the sub-core is halted again after it (SC-WIN-05, D-SC-10, Impl spec §6 T2)
  ast_3708_step_halted_after: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_step_q && !fv_run_src)) -> halted_o
  );

  // The STEP clock executes one state: the next STATUS read shows its next state (SC-WIN-05, D-SC-10, Impl
  // spec §6 T2)
  ast_3708_step_one_clock: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_status && fv_out2 && $past(fv_step_q && !fv_c_srst, 2)) ->
        (rdata_o[4:0] == $past(fv_next, 2))
  );

  // (IS_MASTER = 1) the same, seen on mstate_o (SC-WIN-05, D-SC-10, Impl spec §6 T2)
  ast_3708_step_one_clock_mstate: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER != 0 && fv_out1 && $past(fv_step_q && !fv_c_srst)) ->
        (mstate_o == $past(fv_next[2:0]))
  );

  // A CTRL write with STEP = 1 while running has no effect, unless a 32/0 hold starts
  // in the next clock (SC-WIN-05; 32/0 hold: D-SC-8)
  ast_3709_step_while_running_ignored: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && !fv_partner_m32 && $past(fv_c_step && !fv_halted_eff && !fv_halt_src)) -> !halted_o
  );

  // (IS_MASTER = 0) while m_split_i = 32/0, the sub-core is halted and ignores
  // run_i, CTRL.RUN and CTRL.STEP (D-SC-8, S-3, SC-PRG-03)
  ast_3710_partner_32_held_halted: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER == 0 && m_split_i == 2'd2) -> halted_o
  );

  // (IS_MASTER = 0) while held by 32/0, the state does not change (D-SC-8, S-3, SC-PRG-03)
  ast_3710_partner_32_state_holds: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER == 0 && fv_rd_status && fv_out2 && $past(m_split_i == 2'd2 && !fv_c_srst, 2)) ->
        (rdata_o[4:0] == $past(fv_state, 2))
  );

  // CTRL.SOFT_RESET does not change the halted state, unless a 32/0 hold starts in the
  // next clock (D-SC-18, SC-WIN-03, Impl spec §6 T6; 32/0 hold: D-SC-8)
  ast_3711_soft_reset_keeps_halted: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && !fv_partner_m32 && $past(fv_c_srst && !fv_run_src && !fv_halt_src)) ->
        (halted_o == $past(halted_o))
  );

  // ---------------------------------------------------------------------------
  // err_o
  // ---------------------------------------------------------------------------

  // An error flag is cleared only by an accepted CTRL write with CLR_ERR = 1, and a
  // flag set in the same clock stays set (SC-STS-01, D-SC-12)
  ast_3615_err_cleared_only_by_clr: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_err != 3'd0 && !fv_ctrl[6])) -> err_o
  );

  // After CLR_ERR, only the flags set in the same clock stay set (SC-STS-01, D-SC-12)
  ast_3615_err_set_beats_clr: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_out1 && $past(fv_ctrl[6])) -> (err_o == ($past(fv_err_set) != 3'd0))
  );

  // err_o = 1 exactly when any of FA_EMPTY, FB_OVR, FA_OVR is set (D-SC-13, Impl spec §4.14)
  ast_3616_err_o_is_any_err: assert property(
    @(posedge clk) disable iff (!rst_n)
      err_o == (fv_err != 3'd0)
  );

  // ---------------------------------------------------------------------------
  // sig_o
  // ---------------------------------------------------------------------------

  // sig_o[j] = 1 exactly in the clock after a clock in which the SIGj micro-op fires
  // (j = 0, 1), else 0 (SC-STS-03, SB-01, Architecture §4.5)
  ast_3832_sig_pulse: assert property(
    @(posedge clk) disable iff (!rst_n)
      fv_out1 -> (sig_o == ($past(fv_c_srst) ? 2'd0 : $past({fv_uop[U_SIG1], fv_uop[U_SIG0]})))
  );

  // EXT level = OR of the MASK-enabled sources {E0-E3, T1P, T2P, MAILBOX[MB_SEL],
  // sig_i[SIG_SEL], RXFULL, any error flag}; observed in the branch of a state
  // testing C15 with EXT.STICKY = 0 (SC-EXT-01, Architecture §4.8)
  ast_3815_ext_level: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_status && fv_out2 &&
       $past(fv_plain_step && fv_instr[31:27] == 5'd15 && !fv_ext_cfg[15], 2)) ->
        (rdata_o[4:0] == $past(fv_ext_level ? fv_instr[26:22] : fv_instr[21:17], 2))
  );

  // SIG latency: a SIG micro-op of one state changes the state of a state waiting on
  // that SIG line through EXT 2 clocks later; checked on the sub-core's own lines
  // (3401). The read in W = t+2 returns the state of t+2 (Requirements §12, Integration spec §6 T3)
  ast_3916_sig_latency: assert property(
    @(posedge clk) disable iff (!rst_n)
      (fv_rd_status && fv_out3 && $past(fv_uop[U_SIG0] || fv_uop[U_SIG1], 3) &&
       $past(fv_plain_step && fv_instr[31:27] == 5'd15 && fv_ext_cfg[7] && fv_ext_level &&
             !fv_ext_cfg[15], 2)) ->
        (rdata_o[4:0] == $past(fv_instr[26:22], 2))
  );

  // ---------------------------------------------------------------------------
  // split_o
  // ---------------------------------------------------------------------------

  // (IS_MASTER = 1) split_o = the SPLIT field of the last applied SEQ_CFG write
  // (Architecture §4.10, §4.11, SC-PRG-03)
  ast_3611_split_is_applied_split: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER != 0) -> (split_o == fv_seq_cfg[6:5])
  );

  // ---------------------------------------------------------------------------
  // mstate_o
  // ---------------------------------------------------------------------------

  // (IS_MASTER = 1) mstate_o = bits 2:0 of the state (STATUS[2:0]) (Impl spec §3 port table, Architecture
  // §4.10)
  ast_3619_mstate_is_state: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER != 0) -> (mstate_o == fv_state[2:0])
  );

  // ---------------------------------------------------------------------------
  // mheff_o
  // ---------------------------------------------------------------------------

  // (IS_MASTER = 1) mheff_o = halted_o in every clock (Impl spec §3 port table, D-SC-13)
  ast_3507_mheff_is_halted: assert property(
    @(posedge clk)
      (IS_MASTER != 0) -> (mheff_o == halted_o)
  );

  // ---------------------------------------------------------------------------
  // lo_o
  // ---------------------------------------------------------------------------

  // (IS_MASTER = 0) a program write to a lent row (rows 0-7 with m_split_i = 24/8,
  // any row with 32/0) is applied only if m_heff_i = 1 in W as well
  // (SC-WIN-01, Architecture §4.10 loading)
  ast_3610_lent_row_write_rule: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER == 0 && fv_out1 && $past(fv_prog_lent)) ->
        (lo_o == fv_lo_exp && hi_o == fv_hi_exp)
  );

  // (IS_MASTER = 0) lo_o = own row (state[2:0]) with m_split_i = 16/16, and own row
  // m_state_i with m_split_i = 24/8 or 32/0 (SC-PRG-03, SC-PRG-04, Architecture §4.10)
  ast_3726_lo_row_select: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER == 0) -> (lo_o == fv_lo_exp)
  );

  // (IS_MASTER = 0) a program row write applied in W shows on lo_o / hi_o from W+1
  // when that row is selected (Requirements §12, Impl spec §3 bus window)
  ast_3728_row_write_w_plus_1: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER == 0 && fv_out1 && $past(fv_prog_applied)) ->
        (lo_o == fv_lo_exp && hi_o == fv_hi_exp)
  );

  // ---------------------------------------------------------------------------
  // hi_o
  // ---------------------------------------------------------------------------

  // (IS_MASTER = 0) hi_o = own row 8 + state[2:0] with m_split_i = 16/16 or 24/8, and
  // own row 8 + m_state_i with m_split_i = 32/0 (SC-PRG-03, SC-PRG-04, Architecture §4.10)
  ast_3727_hi_row_select: assert property(
    @(posedge clk) disable iff (!rst_n)
      (IS_MASTER == 0) -> (hi_o == fv_hi_exp)
  );

  // ---------------------------------------------------------------------------
  // Covers
  // ---------------------------------------------------------------------------

  // SA_CFG is rewritten with the same value while SA is mid-word (allowed by 3102)
  cov_3102_same_sa_cfg_mid_word: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_wr_sa_cfg && wdata_i == fv_sa_cfg && fv_sa_partial
  );

  // A read is checked in W+1 with non-zero data (BUS-02)
  cov_3115_read_nonzero: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rd_q && rdata_o != 16'd0
  );

  // Back-to-back reads: a read accepted in W and in W+1
  cov_3115_back_to_back_reads: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rd_q && fv_rd
  );

  // STATUS read while running, with an NTF flag and an error flag set (3602)
  cov_3602_status_read_flags: cover property(
    @(posedge clk) disable iff (!rst_n)
      rd_was(fv_rd_q, fv_rd_addr_q, OFF_STATUS) && rdata_o[9:7] != 3'd0 && rdata_o[12:10] != 3'd0
  );

  // MAILBOX written then read back non-zero (3603)
  cov_3603_mailbox_readback: cover property(
    @(posedge clk) disable iff (!rst_n)
      rd_was(fv_rd_q, fv_rd_addr_q, OFF_MAILBOX) && rdata_o[3:0] != 4'd0
  );

  // LEVELS read with FIFO A full and FIFO B full (3604)
  cov_3604_levels_full: cover property(
    @(posedge clk) disable iff (!rst_n)
      rd_was(fv_rd_q, fv_rd_addr_q, OFF_LEVELS) && rdata_o[3:0] == 4'd4 && rdata_o[7:4] == 4'd2
  );

  // A FIFO B word is popped with non-zero data (3605, 3607)
  cov_3605_fb_pop_data: cover property(
    @(posedge clk) disable iff (!rst_n)
      rd_was(fv_rd_q, fv_rd_addr_q, OFF_FB_POP) && rdata_o != 16'd0
  );

  // Each debug word is read with non-zero data (3606)
  cov_3606_dbg_t1_nonzero: cover property(
    @(posedge clk) disable iff (!rst_n)
      rd_was(fv_rd_q, fv_rd_addr_q, OFF_DBG_T1) && rdata_o != 16'd0
  );

  // Debug 0x0C (SA register) is read non-zero
  cov_3606_dbg_sa_nonzero: cover property(
    @(posedge clk) disable iff (!rst_n)
      rd_was(fv_rd_q, fv_rd_addr_q, OFF_DBG_SA) && rdata_o != 16'd0
  );

  // Debug 0x0F (event register) is read non-zero
  cov_3606_dbg_evr_nonzero: cover property(
    @(posedge clk) disable iff (!rst_n)
      rd_was(fv_rd_q, fv_rd_addr_q, OFF_DBG_EVR) && rdata_o != 16'd0
  );

  // A configuration write is accepted while running and ignored (G-07)
  cov_3608_cfg_write_while_running: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_cfg_wr && !fv_cfg_applied
  );

  // A configuration write is applied (sub-core halted) (G-07)
  cov_3609_cfg_write_applied: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_cfg_applied
  );

  // RUN and a breakpoint hit in the same clock (3707 same-clock case)
  cov_3707_run_and_bp_same_clock: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_bp_now && fv_run_src
  );

  // SOFT_RESET while running, with SA armed (3712, T6)
  cov_3712_soft_reset_running: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_c_srst && fv_running && fv_sa_armed
  );

  // PRE0 and PRE1 hit together (PRE0 wins) (3717)
  cov_3717_pre0_and_pre1: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_hit0 && fv_hit1
  );

  // A gated preemption hits in a state with PE (3717)
  cov_3717_gated_pre: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_hit1 && !fv_pre1[9] && fv_instr[16]
  );

  // DISP 8-way with a non-zero field (3719)
  cov_3719_disp_8way: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_disp && fv_disp_cfg[6] && fv_disp_field != 5'd0
  );

  // (IS_MASTER = 1) a state 16-31 is executed; (IS_MASTER = 0) 24/8 upper half (3723, 3724)
  cov_3723_master_high_state: cover property(
    @(posedge clk) disable iff (!rst_n)
      IS_MASTER != 0 && fv_running && fv_state[4]
  );

  // (IS_MASTER = 0) runs with m_split_i = 24/8
  cov_3724_partner_24_running: cover property(
    @(posedge clk) disable iff (!rst_n)
      IS_MASTER == 0 && fv_running && m_split_i == 2'd1
  );

  // Counter strobes collide (LDP with INC) (3725)
  cov_3725_cnt_conflict: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_cnt_conflict && fv_uop[U_CNT_LDP]
  );

  // A MARK word and a CAP word are popped (3807, 3808)
  cov_3807_mark_popped: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_fb_pop && fv_fb_head_kind == FB_KIND_MARK
  );

  // A CAP word is popped
  cov_3808_cap_popped: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_fb_pop && fv_fb_head_kind == FB_KIND_CAP
  );

  // A sticky event is consumed by a taken branch (3814)
  cov_3814_sticky_consumed: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_running && fv_cond_true && fv_instr[31:27] < 5'd4 && fv_sticky != 4'd0
  );

  // T1 reaches P (free running), and P with a fraction carry (3818, 3823)
  cov_3818_t1_period: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_t1_mp
  );

  // T2 steps on a /16 tick (PSC = 1) (3819)
  cov_3819_t2_tick_step: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_t2_run && fv_t2_tick && !fv_t2_mp && fv_t2_cnt != 16'd0
  );

  // A restart by event (not GO) (3820)
  cov_3820_t1_restart_by_event: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_t1_restart && !fv_uop[U_T1_GO]
  );

  // T1 reaches P with a fraction carry
  cov_3823_t1_period_with_carry: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_t1_mp && fv_t1_ext
  );

  // SB completes a word (SBD) and a stream push (3830)
  cov_3830_sb_done: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_sb_done
  );

  // SB pushes a word in stream mode
  cov_3830_sb_stream_push: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_sb_push && fv_sb_cfg[10]
  );

  // The first SOFT_RESET after reset, then an output driven (3302, 3303)
  cov_3302_output_driven_after_soft_reset: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_srst_seen && qoe_o != 6'd0
  );

  // Each pin code is applied to the symbolic output (3902, 3903)
  cov_3902_code_toggle: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_k_ok && fv_code_k == 3'd4
  );

  // Code 7 on the symbolic output
  cov_3902_code_idle: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_k_ok && fv_code_k == 3'd7
  );

  // The lane group gets a code (OSEL 6)
  cov_3904_lane_group: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_fire && fv_instr[15:13] == 3'd6 && fv_instr[12:10] != 3'd0
  );

  // A pattern is applied and the lane group gets a code (3904, 3905)
  cov_3905_pattern: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_fire && fv_instr[15:13] == 3'd7 && fv_instr[12:10] >= 3'd1 && fv_instr[12:10] <= 3'd5
  );

  // An output follows a timer wave and changes (3907, 3915)
  cov_3907_aux_clk_toggles: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_out_aux_clk != 6'd0 && q_o != $past(q_o)
  );

  // An NPART pair (3908)
  cov_3908_npart: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_k_ok && fv_out_npart[fv_k] && !fv_out_npart[fv_kp]
  );

  // Bounded wait 3914: event to q_o in 3 clocks
  cov_3914_event_latency_path: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_out3 && $past(fv_ev_wait_hit, 3) && $past(fv_plain_step, 2) && $past(fv_plain_step, 1) &&
      $past(fv_code != 18'd0)
  );

  // Bounded wait 3915: T1 at PER to q_o in 3 clocks
  cov_3915_timer_latency_path: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_out3 && $past(fv_tmr_wait_hit, 3) && $past(fv_plain_step, 2) && $past(fv_plain_step, 1) &&
      $past(fv_code != 18'd0)
  );

  // Bounded wait 3917: SA micro-op to q_o in 2 clocks
  cov_3917_sa_uop_latency_path: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_out2 && $past(fv_uop[U_SA_LOAD] && fv_out_sa_mode != 6'd0, 2) && q_o != $past(q_o)
  );

  // SA sends a whole word and reloads in stream mode (3827)
  cov_3827_sa_stream_reload: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_sa_reload
  );

  // Code 3 on the symbolic output
  cov_3903_code_release: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_k_ok && fv_code_k == 3'd3
  );

  // OE_LANE drives and releases with the lane (3909)
  cov_3909_oe_lane_release: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_out_oe_lane != 6'd0 && qoe_o != $past(qoe_o)
  );

  // FIFO A filled to 4, then a push dropped with FA_OVR (3802)
  cov_3802_fa_overflow: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_fa_ovr_set
  );

  // A push and a pop in the same clock (3804)
  cov_3804_push_and_pop: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_fa_push && fv_fa_pop
  );

  // SB word and MARK written in one clock (UART RX SB.PUSH, MARK) (3806, T5)
  cov_3806_two_fb_writes: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_fb_writes == 2'd2
  );

  // A FIFO B write dropped with FB_OVR (3806)
  cov_3806_fb_overflow: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_fb_ovr_set
  );

  // NTF set and acked in the same clock (3613)
  cov_3613_ntf_set_and_ack: cover property(
    @(posedge clk) disable iff (!rst_n)
      (fv_ntf_set & fv_ack) != 3'd0
  );

  // SOFT_RESET | RUN in one write while halted (SC-WIN-02)
  cov_3704_soft_reset_and_run: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_c_srst && fv_c_run && fv_halted
  );

  // Started by run_i, then halted by the HALT micro-op (3701, 3705)
  cov_3705_halt_uop: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_uop[U_HALT]
  );

  // A breakpoint hit, then STEP from it (3706, 3708)
  cov_3706_bp_hit: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_bp_now
  );

  // STEP from a breakpoint
  cov_3708_step_from_bp: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_step_q && fv_bp_hit
  );

  // The STATUS read that checks a STEP clock's state (bounded wait: W+2 of the STEP) (3708)
  cov_3708_status_after_step: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rd_status && fv_out2 && $past(fv_step_q, 2)
  );

  // CLR_ERR in the clock of a new error (3615)
  cov_3615_err_set_and_clr: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_ctrl[6] && fv_err_set != 3'd0
  );

  // EXT taken on a mailbox bit (3815)
  cov_3815_ext_on_mailbox: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_plain_step && fv_instr[31:27] == 5'd15 && fv_ext_level && fv_ext_cfg[6]
  );

  // Bounded wait 3916: SIG to state change in 2 clocks
  cov_3916_sig_latency_path: cover property(
    @(posedge clk) disable iff (!rst_n)
      fv_rd_status && fv_out3 && $past(fv_uop[U_SIG0] || fv_uop[U_SIG1], 3) &&
      $past(fv_plain_step && fv_instr[31:27] == 5'd15 && fv_ext_cfg[7] && fv_ext_level, 2)
  );

  // (IS_MASTER = 0) a lent-row write is blocked because the master runs (3610)
  cov_3610_lent_write_blocked: cover property(
    @(posedge clk) disable iff (!rst_n)
      IS_MASTER == 0 && fv_prog_lent && fv_halted_eff && !m_heff_i
  );

endmodule

// fv_subcore_pkg: constants, field helpers and waveform-name functions shared by
// the fv_subcore property files. Everything here is taken from the
// specs (Architecture §4.1-§4.11, Requirements §10.2, Impl spec §3 / §4.1 read
// map used as a map only), never from the RTL.
// Testplan: ../testplan/subcore_fv_testplan.md

package fv_subcore_pkg;

  // ---------------------------------------------------------------------------
  // Bus window offsets (Architecture §6.2, Requirements §10.2)
  // ---------------------------------------------------------------------------
  localparam logic [6:0] OFF_CTRL     = 7'h00;
  localparam logic [6:0] OFF_STATUS   = 7'h01;
  localparam logic [6:0] OFF_NTF_ACK  = 7'h02;
  localparam logic [6:0] OFF_MAILBOX  = 7'h03;
  localparam logic [6:0] OFF_FA_PUSH  = 7'h04;
  localparam logic [6:0] OFF_FA_PUSHT = 7'h05;
  localparam logic [6:0] OFF_FB_POP   = 7'h06;
  localparam logic [6:0] OFF_LEVELS   = 7'h07;
  localparam logic [6:0] OFF_DBG_ENT  = 7'h08;   // debug (O-04 map, Impl spec §4.1)
  localparam logic [6:0] OFF_DBG_CNT  = 7'h09;
  localparam logic [6:0] OFF_DBG_T1   = 7'h0A;
  localparam logic [6:0] OFF_DBG_T2   = 7'h0B;
  localparam logic [6:0] OFF_DBG_SA   = 7'h0C;
  localparam logic [6:0] OFF_DBG_SB   = 7'h0D;
  localparam logic [6:0] OFF_DBG_FAH  = 7'h0E;
  localparam logic [6:0] OFF_DBG_EVR  = 7'h0F;
  localparam logic [6:0] OFF_CFG_LO   = 7'h10;
  localparam logic [6:0] OFF_CFG_HI   = 7'h31;
  localparam logic [6:0] OFF_PROG_LO  = 7'h40;
  localparam logic [6:0] OFF_PROG_HI  = 7'h5F;

  // Configuration word index = offset - 0x10 (Architecture §4.11)
  localparam int CFG_T1_PER   = 0;    // 0x10
  localparam int CFG_T1_CMP   = 1;    // 0x11
  localparam int CFG_T1_CTL   = 2;    // 0x12
  localparam int CFG_T1_FRAC  = 3;    // 0x13
  localparam int CFG_T2_PER   = 4;    // 0x14
  localparam int CFG_T2_CMP   = 5;    // 0x15
  localparam int CFG_T2_CTL   = 6;    // 0x16
  localparam int CFG_CNT_PRE  = 7;    // 0x17
  localparam int CFG_CNT_CTL  = 8;    // 0x18
  localparam int CFG_M_VAL    = 9;    // 0x19
  localparam int CFG_M_MASK   = 10;   // 0x1A
  localparam int CFG_SA       = 11;   // 0x1B
  localparam int CFG_SB       = 12;   // 0x1C
  localparam int CFG_EVU0     = 13;   // 0x1D-0x20
  localparam int CFG_OUT0     = 17;   // 0x21-0x26
  localparam int CFG_EXT      = 23;   // 0x27
  localparam int CFG_SEQ      = 24;   // 0x28
  localparam int CFG_DISP     = 25;   // 0x29
  localparam int CFG_PRE0     = 26;   // 0x2A
  localparam int CFG_PRE1     = 27;   // 0x2B
  localparam int CFG_PATO0    = 28;   // 0x2C-0x31
  localparam int CFG_WORDS    = 34;

  // Micro-op codes (Architecture §4.5)
  localparam logic [4:0] U_NOP     = 5'd0;
  localparam logic [4:0] U_SA_LOAD = 5'd1;
  localparam logic [4:0] U_SA_STEP = 5'd2;
  localparam logic [4:0] U_SA_STOP = 5'd3;
  localparam logic [4:0] U_SB_ARM  = 5'd4;
  localparam logic [4:0] U_SB_STEP = 5'd5;
  localparam logic [4:0] U_SB_PUSH = 5'd6;
  localparam logic [4:0] U_SB_STOP = 5'd7;
  localparam logic [4:0] U_T1_GO   = 5'd8;
  localparam logic [4:0] U_T1_STOP = 5'd9;
  localparam logic [4:0] U_T2_GO   = 5'd10;
  localparam logic [4:0] U_T2_STOP = 5'd11;
  localparam logic [4:0] U_CNT_LDP = 5'd12;
  localparam logic [4:0] U_CNT_LDF = 5'd13;
  localparam logic [4:0] U_CNT_LDB = 5'd14;
  localparam logic [4:0] U_CNT_DEC = 5'd15;
  localparam logic [4:0] U_CLR_E0  = 5'd16;   // 16-19: CLR.E0-E3
  localparam logic [4:0] U_CLR_EXT = 5'd20;
  localparam logic [4:0] U_SIG0    = 5'd21;
  localparam logic [4:0] U_SIG1    = 5'd22;
  localparam logic [4:0] U_NTF1    = 5'd23;   // 23-25: NTF1-NTF3
  localparam logic [4:0] U_MARK    = 5'd26;
  localparam logic [4:0] U_SA_SKIP = 5'd27;
  localparam logic [4:0] U_HALT    = 5'd28;
  localparam logic [4:0] U_CNT_INC = 5'd29;
  localparam logic [4:0] U_CAP     = 5'd30;
  localparam logic [4:0] U_DISP    = 5'd31;

  // Output modes of the output model (Requirements SC-OUT-01)
  localparam logic [1:0] MODE_VAL = 2'd0;
  localparam logic [1:0] MODE_SA  = 2'd1;
  localparam logic [1:0] MODE_AUX = 2'd2;

  // FIFO B entry kinds (debug only: which writer wrote the word)
  localparam logic [1:0] FB_KIND_SB   = 2'd1;
  localparam logic [1:0] FB_KIND_MARK = 2'd2;
  localparam logic [1:0] FB_KIND_CAP  = 2'd3;

  // ---------------------------------------------------------------------------
  // Field helpers
  // ---------------------------------------------------------------------------

  // Lane count from a 2-bit LANES code: 1, 2, 4, 8 (Architecture §4.11 SA_CFG/SB_CFG)
  function automatic logic [4:0] lanes_of(input logic [1:0] code);
    return 5'd1 << code;
  endfunction

  // Word length N = [3:0] + 1 of SA_CFG / SB_CFG (1..16)
  function automatic logic [4:0] n_of(input logic [15:0] cfg);
    return {1'b0, cfg[3:0]} + 5'd1;
  endfunction

  // N is a multiple of the lane count (Architecture §4.6 SA, "as for SA" for SB)
  function automatic logic n_mult_of_lanes(input logic [15:0] cfg);
    logic [4:0] n, l;
    n = n_of(cfg);
    l = lanes_of(cfg[6:5]);
    return (n & (l - 5'd1)) == 5'd0;
  endfunction

  // Event select of SA/SB (EV: T1P T1C T2P T2C E0-E3)
  function automatic logic shf_event(input logic [2:0] ev, input logic [3:0] e,
                                     input logic t1p, input logic t1c,
                                     input logic t2p, input logic t2c);
    case (ev)
      3'd0: return t1p;
      3'd1: return t1c;
      3'd2: return t2p;
      3'd3: return t2c;
      default: return e[ev - 3'd4];
    endcase
  endfunction

  // ---------------------------------------------------------------------------
  // Waveform names (ASCII, used by the fv_dbg_* signals of fv_subcore_e2e.sv)
  // ---------------------------------------------------------------------------

  // Decimal digit as ASCII
  function automatic logic [7:0] dig(input logic [3:0] d);
    return 8'h30 + {4'd0, d};
  endfunction

  // Bus window offset name (12 characters)
  function automatic logic [8*12-1:0] off_name(input logic [6:0] a);
    case (a)
      7'h00: return "CTRL        ";
      7'h01: return "STATUS      ";
      7'h02: return "NTF_ACK     ";
      7'h03: return "MAILBOX     ";
      7'h04: return "FA_PUSH     ";
      7'h05: return "FA_PUSH_TAG ";
      7'h06: return "FB_POP      ";
      7'h07: return "LEVELS      ";
      7'h08: return "DBG_ENT_STK ";
      7'h09: return "DBG_CNT     ";
      7'h0A: return "DBG_T1      ";
      7'h0B: return "DBG_T2      ";
      7'h0C: return "DBG_SA      ";
      7'h0D: return "DBG_SB      ";
      7'h0E: return "DBG_FA_HEAD ";
      7'h0F: return "DBG_EVR     ";
      7'h10: return "T1_PER      ";
      7'h11: return "T1_CMP      ";
      7'h12: return "T1_CTL      ";
      7'h13: return "T1_FRAC     ";
      7'h14: return "T2_PER      ";
      7'h15: return "T2_CMP      ";
      7'h16: return "T2_CTL      ";
      7'h17: return "CNT_PRE     ";
      7'h18: return "CNT_CTL     ";
      7'h19: return "MATCH_VAL   ";
      7'h1A: return "MATCH_MASK  ";
      7'h1B: return "SA_CFG      ";
      7'h1C: return "SB_CFG      ";
      7'h1D: return "EVU0        ";
      7'h1E: return "EVU1        ";
      7'h1F: return "EVU2        ";
      7'h20: return "EVU3        ";
      7'h21: return "OUT0        ";
      7'h22: return "OUT1        ";
      7'h23: return "OUT2        ";
      7'h24: return "OUT3        ";
      7'h25: return "OUT4        ";
      7'h26: return "OUT5        ";
      7'h27: return "EXT_CFG     ";
      7'h28: return "SEQ_CFG     ";
      7'h29: return "DISP_CFG    ";
      7'h2A: return "PRE0        ";
      7'h2B: return "PRE1        ";
      7'h2C: return "PATO0       ";
      7'h2D: return "PATO1       ";
      7'h2E: return "PATO2       ";
      7'h2F: return "PATO3       ";
      7'h30: return "PATO4       ";
      7'h31: return "PATO5       ";
      default:
        if (a >= OFF_PROG_LO && a <= OFF_PROG_HI)
          // "PROG_R07_LO " / "PROG_R07_HI ": row s at 0x40 + 2s (bits 15:0), 0x41 + 2s (bits 31:16)
          return {"PROG_R", dig(a[4:1] >= 4'd10 ? 4'd1 : 4'd0), dig(a[4:1] >= 4'd10 ? a[4:1] - 4'd10 : a[4:1]),
                  a[0] ? "_HI " : "_LO "};
        else
          return "UNUSED      ";
    endcase
  endfunction

  // Micro-op name (8 characters, Architecture §4.5)
  function automatic logic [8*8-1:0] uop_name(input logic [4:0] u);
    case (u)
      5'd0:  return "NOP     ";
      5'd1:  return "SA.LOAD ";
      5'd2:  return "SA.STEP ";
      5'd3:  return "SA.STOP ";
      5'd4:  return "SB.ARM  ";
      5'd5:  return "SB.STEP ";
      5'd6:  return "SB.PUSH ";
      5'd7:  return "SB.STOP ";
      5'd8:  return "T1.GO   ";
      5'd9:  return "T1.STOP ";
      5'd10: return "T2.GO   ";
      5'd11: return "T2.STOP ";
      5'd12: return "CNT.LDP ";
      5'd13: return "CNT.LDF ";
      5'd14: return "CNT.LDB ";
      5'd15: return "CNT.DEC ";
      5'd16: return "CLR.E0  ";
      5'd17: return "CLR.E1  ";
      5'd18: return "CLR.E2  ";
      5'd19: return "CLR.E3  ";
      5'd20: return "CLR.EXT ";
      5'd21: return "SIG0    ";
      5'd22: return "SIG1    ";
      5'd23: return "NTF1    ";
      5'd24: return "NTF2    ";
      5'd25: return "NTF3    ";
      5'd26: return "MARK    ";
      5'd27: return "SA.SKIP ";
      5'd28: return "HALT    ";
      5'd29: return "CNT.INC ";
      5'd30: return "CAP     ";
      default: return "DISP    ";
    endcase
  endfunction

  // Condition name (6 characters, Architecture §4.3)
  function automatic logic [8*6-1:0] cond_name(input logic [4:0] c);
    case (c)
      5'd0:  return "E0    ";
      5'd1:  return "E1    ";
      5'd2:  return "E2    ";
      5'd3:  return "E3    ";
      5'd4:  return "T1P   ";
      5'd5:  return "T1C   ";
      5'd6:  return "T2P   ";
      5'd7:  return "T2C   ";
      5'd8:  return "SAD   ";
      5'd9:  return "SBD   ";
      5'd10: return "CNT0  ";
      5'd11: return "SBIT  ";
      5'd12: return "MATCH ";
      5'd13: return "TXNE  ";
      5'd14: return "TXTAG ";
      5'd15: return "EXT   ";
      default:   // "IN_R07": IN_R[c - 16]
        return {"IN_R", dig((c - 5'd16) >= 5'd10 ? 4'd1 : 4'd0),
                dig((c - 5'd16) >= 5'd10 ? 4'(c - 5'd26) : 4'(c - 5'd16))};
    endcase
  endfunction

  // Pin code name (4 characters, Architecture §4.4)
  function automatic logic [8*4-1:0] code_name(input logic [2:0] p);
    case (p)
      3'd0: return "-   ";
      3'd1: return "0   ";
      3'd2: return "1   ";
      3'd3: return "Z   ";
      3'd4: return "^   ";
      3'd5: return "SA  ";
      3'd6: return "AUX ";
      default: return "IDLE";
    endcase
  endfunction

  // Pin action name (10 characters): "O3=1", "LANES=SA", "PAT2", "ALL=Z", "ALL=IDLE"
  function automatic logic [8*10-1:0] pin_name(input logic [2:0] osel, input logic [2:0] pop);
    if (osel <= 3'd5)
      return (pop == 3'd0) ? "-         " : {"O", dig({1'b0, osel}), "=", code_name(pop), "   "};
    else if (osel == 3'd6)
      return (pop == 3'd0) ? "-         " : {"LANES=", code_name(pop)};
    else
      case (pop)
        3'd0: return "-         ";
        3'd6: return "ALL=Z     ";
        3'd7: return "ALL=IDLE  ";
        default: return {"PAT", dig({1'b0, pop}), "      "};
      endcase
  endfunction

endpackage

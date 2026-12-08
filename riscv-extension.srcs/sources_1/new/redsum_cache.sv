`timescale 1ns / 1ps
// ============================================================================
// redsum_cache -- direct-mapped, read-only cache of TABLE VALUES used by the
// redsum instruction. Index-list reads are never cached.
//
//   key   = row index read from the index list (only bits [KEY_W-1:0] matter:
//           the table address is (TABBASE + 4*idx) mod 2^20, so indices that
//           differ only above bit 17 name the same word)
//   set   = key[IW-1:0]           (IW = log2(ENTRIES))
//   tag   = key[KEY_W-1:IW]
//   entry = {valid, tag, 32-bit value}
//
// Invalidation: all valid bits clear on reset and on `inval` (cfgtab).
// Correctness assumption (documented ISA rule): the table is not modified
// between a cfgtab and the redsum operations that use it. Software that
// modifies the table must re-issue cfgtab before the next redsum.
// ============================================================================
module redsum_cache #(
    parameter int ENTRIES = 16,      // power of two, >= 2
    parameter int KEY_W   = 18       // index bits that affect the address
)(
    input  wire        clk,
    input  wire        rst,
    input  wire        inval,

    input  wire [31:0] lookup_idx,
    output wire        hit,
    output wire [31:0] hit_data,

    input  wire        fill_en,
    input  wire [31:0] fill_idx,
    input  wire [31:0] fill_data
);
    localparam int IW = $clog2(ENTRIES);
    localparam int TW = KEY_W - IW;

    reg [ENTRIES-1:0] valid;
    reg [TW-1:0]      tags  [0:ENTRIES-1];
    reg [31:0]        vals  [0:ENTRIES-1];

    wire [IW-1:0] l_set = lookup_idx[IW-1:0];
    wire [TW-1:0] l_tag = lookup_idx[KEY_W-1:IW];
    wire [IW-1:0] f_set = fill_idx[IW-1:0];
    wire [TW-1:0] f_tag = fill_idx[KEY_W-1:IW];

    assign hit      = valid[l_set] && (tags[l_set] == l_tag);
    assign hit_data = vals[l_set];

    always @(posedge clk) begin
        if (rst || inval)
            valid <= '0;
        else if (fill_en)
            valid[f_set] <= 1'b1;
    end

    // tag/data arrays need no reset (guarded by valid) -> LUTRAM-friendly
    always @(posedge clk) begin
        if (fill_en) begin
            tags[f_set] <= f_tag;
            vals[f_set] <= fill_data;
        end
    end
endmodule

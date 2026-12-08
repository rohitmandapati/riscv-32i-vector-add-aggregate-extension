`timescale 1ns / 1ps

module alu # (
    parameter int OP_WIDTH = 1
)(
    input logic [OP_WIDTH-1:0] op1,
    input logic [OP_WIDTH-1:0] op2,
    input logic [4:0] control,
    output logic [OP_WIDTH-1:0] res,
    output logic error
    );
    
    always_comb begin
        error = 0;
        res = '0;
    
        case (control) // riscv compliant alu instructions
            0:  res = op1 + op2;
            1:  res = op1 << op2[4:0];
            4:  res = op1 ^ op2;
            5:  res = op1 >> op2[4:0];
            6:  res = op1 | op2;
            7:  res = op1 & op2;
            8:  res = op1 - op2;
            13: res = $signed(op1) >>> op2[4:0];
            
            default: begin
                res = 0;
                error = 1;
            end
        endcase
    end
endmodule
"""Benchmark programs (A = scalar software, B/C = cfgtab+redsum) and the
memory layout shared by every configuration.

Memory layout (byte addresses, all inside the 1 MiB / 20-bit AXI space):
  0x00000-0x01FFF  code (<= 2048 instructions)
  0x02000-0x02FFF  index list (<= 1024 x 32-bit node IDs)        IDX_BASE
  0x04000-0x07FFF  feature table (4096 x 32-bit values)           TAB_BASE
  0x08000          RESULT word (program stores the sum here)      RESULT_ADDR
  0x08004          FLAG word (used by the reset test)             FLAG_ADDR
  0x10000-0x13FFF  second table (cfgtab-invalidation test)        TAB2_BASE

Register convention (all programs): a0 (x10) = sum, a1 = index pointer,
a2 = N, s0 = table base. Every program ends with `sw a0, RESULT; ebreak`.
The measured window runs from setup through the result store (including its
AXI write response) and the EBREAK; it does NOT include any external/host
readout of the result, which the testbench does by backdoor after the halt.

The ISA has no JAL/JALR/AUIPC, so loops use conditional branches only, and
`li` expands to LUI+ADDI (or ADDI alone).
"""

IDX_BASE = 0x2000
TAB_BASE = 0x4000
RESULT_ADDR = 0x8000
FLAG_ADDR = 0x8004
TAB2_BASE = 0x10000
TABLE_ROWS = 4096

# custom-0 encodings (R-type): .insn r opcode, funct3, funct7, rd, rs1, rs2
def CFGTAB(rs1):
    return f".insn r 0x0B, 0, 0, x0, {rs1}, x0"


def REDSUM(rd, rs1, rs2):
    return f".insn r 0x0B, 1, 0, {rd}, {rs1}, {rs2}"


PROLOGUE = """
    .text
    .globl _start
_start:
"""

EPILOGUE = f"""
kernel_end:
    lui  t0, {RESULT_ADDR >> 12:#x}
    sw   a0, {RESULT_ADDR & 0xFFF}(t0)
    ebreak
"""


def setup(n, idx_base=IDX_BASE, tab_base=TAB_BASE):
    return f"""
    li   a1, {idx_base:#x}
    li   a2, {n}
    li   s0, {tab_base:#x}
    li   a0, 0
"""


def prog_A_simple(n):
    """Straightforward scalar loop: 7 instructions per element."""
    return PROLOGUE + setup(n) + """
kernel_start:
    beq  a2, x0, kernel_end
    slli t6, a2, 2
    add  t6, a1, t6          # end pointer
loop:
    lw   t0, 0(a1)           # index
    slli t0, t0, 2
    add  t0, t0, s0
    lw   t0, 0(t0)           # table[index]
    add  a0, a0, t0
    addi a1, a1, 4
    bne  a1, t6, loop
""" + EPILOGUE


def prog_A_unrolled(n, unroll=8):
    """Optimised scalar software: main loop unrolled `unroll`x (5 instructions
    per element + 2 per iteration), then a 1-element remainder loop. N is a
    runtime register value; nothing is specialised to the data."""
    body = []
    for k in range(unroll):
        body.append(f"""    lw   t0, {4*k}(a1)
    slli t0, t0, 2
    add  t0, t0, s0
    lw   t0, 0(t0)
    add  a0, a0, t0""")
    body = "\n".join(body)
    return PROLOGUE + setup(n) + f"""
kernel_start:
    slli t6, a2, 2
    add  t6, a1, t6          # end pointer
    andi t5, a2, -{unroll}
    slli t5, t5, 2
    add  t5, a1, t5          # end of the unrolled part
    beq  a1, t5, remainder
loop{unroll}:
{body}
    addi a1, a1, {4*unroll}
    bne  a1, t5, loop{unroll}
remainder:
    beq  a1, t6, kernel_end
rem_loop:
    lw   t0, 0(a1)
    slli t0, t0, 2
    add  t0, t0, s0
    lw   t0, 0(t0)
    add  a0, a0, t0
    addi a1, a1, 4
    bne  a1, t6, rem_loop
""" + EPILOGUE


def prog_B(n):
    """Custom-instruction version (used for both B and C hardware)."""
    return PROLOGUE + setup(n) + f"""
kernel_start:
    {CFGTAB('s0')}
    {REDSUM('a0', 'a1', 'a2')}
""" + EPILOGUE


PROGRAMS = {
    "A_simple": prog_A_simple,
    "A_unroll4": lambda n: prog_A_unrolled(n, 4),
    "A_unroll8": lambda n: prog_A_unrolled(n, 8),
    "A_unroll16": lambda n: prog_A_unrolled(n, 16),
    "B_redsum": prog_B,
}

"""Four-feature programs plus a small assembler for ONLY these generated programs.
No compiler/binutils dependency. Every instruction is fixed-width RV32I or
custom-0. Unknown mnemonics, misaligned/out-of-range branches, and bad operands
raise exceptions; there is no relaxation or compressed code.
"""
import re

IDX, TABLE, OUT, MASK = 0x2000, 0x10000, 0x8000, 0xFFFFFFFF
ABI = ("zero ra sp gp tp t0 t1 t2 s0 s1 a0 a1 a2 a3 a4 a5 a6 a7 "
       "s2 s3 s4 s5 s6 s7 s8 s9 s10 s11 t3 t4 t5 t6").split()
REG = {name: i for i, name in enumerate(ABI)}
REG.update({f"x{i}": i for i in range(32)})
REG["fp"] = 8


def assemble(source):
    expanded = []
    for raw in source.splitlines():
        line = raw.split("#")[0].strip()
        if not line:
            continue
        if ":" in line:
            label, line = line.split(":", 1)
            expanded.append(label.strip()+":")
            line = line.strip()
        if not line or line.startswith((".text", ".globl", ".option")):
            continue
        tok = re.split(r"[\s,()]+", line)
        if tok[0] == "li":
            rd, value = tok[1], int(tok[2], 0) & MASK
            signed = value if value < 0x80000000 else value-(1 << 32)
            if -2048 <= signed <= 2047:
                expanded.append(f"addi {rd}, x0, {signed}")
            else:
                lo = (value & 0xFFF)
                if lo & 0x800:
                    lo -= 4096
                upper = ((value + 0x800) >> 12) & 0xFFFFF
                expanded += [f"lui {rd}, {upper}", f"addi {rd}, {rd}, {lo}"]
        else:
            expanded.append(line)
    labels, pc = {}, 0
    for line in expanded:
        if line.endswith(":"):
            assert line[:-1] not in labels
            labels[line[:-1]] = pc
        else:
            pc += 4
    words, pc = [], 0
    for line in expanded:
        if line.endswith(":"):
            continue
        t = [x for x in re.split(r"[\s,()]+", line) if x]
        op = t[0]
        reg = lambda s: REG[s]
        num = lambda s: int(s, 0)
        if op == ".word":
            w = num(t[1])
        elif op == "ebreak":
            w = 0x00100073
        elif op == ".insn":
            assert t[1] == "r" and len(t) == 8
            opcode, f3, f7 = map(num, t[2:5])
            assert opcode == 0x0B and 0 <= f3 < 8 and 0 <= f7 < 128
            w = f7 << 25 | reg(t[7]) << 20 | reg(t[6]) << 15 | f3 << 12 | reg(t[5]) << 7 | opcode
        elif op == "lui":
            imm = num(t[2])
            assert 0 <= imm < 1 << 20
            w = imm << 12 | reg(t[1]) << 7 | 0x37
        elif op in ("add", "sub", "xor", "or", "and"):
            f3 = {"add": 0, "sub": 0, "xor": 4, "or": 6, "and": 7}[op]
            w = (0x20 if op == "sub" else 0) << 25 | reg(t[3]) << 20 | reg(t[2]) << 15 | f3 << 12 | reg(t[1]) << 7 | 0x33
        elif op in ("addi", "andi", "slli"):
            imm = num(t[3])
            assert (0 <= imm < 32) if op == "slli" else (-2048 <= imm <= 2047)
            w = (imm & 0xFFF) << 20 | reg(t[2]) << 15 | {"addi": 0, "andi": 7, "slli": 1}[op] << 12 | reg(t[1]) << 7 | 0x13
        elif op in ("lw", "sw"):
            imm, base = num(t[2]), reg(t[3])
            assert -2048 <= imm <= 2047
            imm &= 0xFFF
            if op == "lw":
                w = imm << 20 | base << 15 | 2 << 12 | reg(t[1]) << 7 | 3
            else:
                w = (imm >> 5) << 25 | reg(t[1]) << 20 | base << 15 | 2 << 12 | (imm & 31) << 7 | 0x23
        elif op in ("beq", "bne"):
            imm = labels[t[3]] - pc
            assert imm % 2 == 0 and -4096 <= imm <= 4094
            imm &= 0x1FFF
            w = ((imm >> 12) & 1) << 31 | ((imm >> 5) & 63) << 25 | reg(t[2]) << 20 | reg(t[1]) << 15 | (op == "bne") << 12 | ((imm >> 1) & 15) << 8 | ((imm >> 11) & 1) << 7 | 0x63
        else:
            raise ValueError(f"Unsupported generated instruction: {line}")
        words.append(w & MASK)
        pc += 4
    return words


def setup(n, ptr=IDX, table=TABLE, out=OUT):
    return f"li a1,{ptr}\nli a2,{n}\nli s0,{table}\nli s1,{out}\n"


def custom(n, ptr=IDX, table=TABLE, out=OUT, rd="a0"):
    move = f"add a0,{rd},x0\n" if rd not in ("a0", "x0") else ""
    return (setup(n, ptr, table, out) + "li a0,0x77\n"
            ".insn r 0x0b,0,0,x0,s0,x0\n"
            ".insn r 0x0b,2,0,x0,s1,x0\n"
            f".insn r 0x0b,3,0,{rd},a1,a2\n"+move+"ebreak\n")


def scalar(n, unroll=16):
    body = []
    for i in range(unroll):
        body += [f"lw t0,{4*i}(a1)", "slli t0,t0,4", "add t0,s0,t0"]
        for k, r in enumerate(("a0", "a3", "a4", "a5")):
            body += [f"lw t1,{4*k}(t0)", f"add {r},{r},t1"]
    rem = ["lw t0,0(a1)", "slli t0,t0,4", "add t0,s0,t0"]
    for k, r in enumerate(("a0", "a3", "a4", "a5")):
        rem += [f"lw t1,{4*k}(t0)", f"add {r},{r},t1"]
    return (setup(n)+"li a0,0\nli a3,0\nli a4,0\nli a5,0\n"
            "slli t6,a2,2\nadd t6,a1,t6\n"
            f"andi t5,a2,-{unroll}\nslli t5,t5,2\nadd t5,a1,t5\n"
            "beq a1,t5,remainder\nloop:\n"+"\n".join(body)
            + f"\naddi a1,a1,{4*unroll}\nbne a1,t5,loop\n"
            "remainder:\nbeq a1,t6,stores\nrem_loop:\n"+"\n".join(rem)
            + "\naddi a1,a1,4\nbne a1,t6,rem_loop\nstores:\n"
            "sw a0,0(s1)\nsw a3,4(s1)\nsw a4,8(s1)\nsw a5,12(s1)\nebreak\n")


def reference(table, indices):
    return [sum(table[i][lane] for i in indices) & MASK for lane in range(4)]


def data_image(table, indices):
    d = {IDX + 4*i: value for i, value in enumerate(indices)}
    d.update({TABLE+16*i+4*k: value for i, row in enumerate(table) for k, value in enumerate(row)})
    d.update({OUT+4*k: 0xDEADC0DE for k in range(4)})
    d[OUT-4] = d[OUT+16] = 0xC0FFEE11
    return d


def self_check():
    assert assemble("addi a0,x0,1") == [0x00100513]
    assert assemble("lw a0,0(a1)") == [0x0005A503]
    assert assemble("sw a0,0(a1)") == [0x00A5A023]
    assert assemble("beq x0,x0,x\nx:\nebreak")[0] == 0x00000263
    assert assemble(".insn r 0x0b,3,0,a0,a1,a2") == [0x00C5B50B]
    assert assemble("li a0,0xffffffff") == [0xFFF00513]

"""Directed, self-checking test programs.

Each test is a dict:
  name, asm, data (dict byte_addr->word), expect (x10 and MEM[RESULT]) or
  expect_x10, expect_err, custom (needs REDSUM_EN=1), plus (extra plusargs),
  variants (None = all applicable).
Expected values are computed here in Python, independently of the RTL.
"""
import random

from programs import (CFGTAB, REDSUM, IDX_BASE, TAB_BASE, TAB2_BASE, RESULT_ADDR,
                      FLAG_ADDR, PROLOGUE, EPILOGUE, setup)
from datagen import make_table, reference_sum

M32 = 0xFFFFFFFF


def s32(x):
    x &= M32
    return x - (1 << 32) if x & 0x80000000 else x


# --------------------------------------------------------------------------
# ISA regression for the ORIGINAL supported subset (runs on every variant)
# --------------------------------------------------------------------------
def isa_regression():
    rnd = random.Random("isa-regression-1")
    # failures are logged (check number) to a list at 0xA000 via short
    # forward branches: long branches would be relaxed into JAL by the
    # assembler, and JAL is not implemented by this CPU.
    lines = [PROLOGUE, "    li s11, 0\n    li s10, 0xA000\n"]
    n = [0]

    def check(reg, val):
        n[0] += 1
        lines.append(f"    addi s11, s11, 1\n    li   t6, {val & M32:#x}\n    beq  {reg}, t6, ok{n[0]}\n"
                     f"    sw   s11, 0(s10)\n    addi s10, s10, 4\nok{n[0]}:\n")

    def li(reg, val):
        lines.append(f"    li   {reg}, {val & M32:#x}\n")

    vals = [0, 1, 2, 0x7FFFFFFF, 0x80000000, M32, 0x12345678, 0xFEDCBA98] + \
           [rnd.getrandbits(32) for _ in range(6)]
    pairs = [(rnd.choice(vals), rnd.choice(vals)) for _ in range(12)]
    for a, b in pairs:
        li("a3", a); li("a4", b)
        sh = b & 31
        ops = {"add": a + b, "sub": a - b, "xor": a ^ b, "or": a | b, "and": a & b,
               "sll": a << sh, "srl": (a & M32) >> sh, "sra": s32(a) >> sh}
        for op, res in ops.items():
            lines.append(f"    {op}  a5, a3, a4\n")
            check("a5", res)
        imm = s32(b << 20) >> 20          # 12-bit signed immediate
        shamt = b & 31
        iops = {"addi": (imm, a + imm), "xori": (imm, a ^ (imm & M32)),
                "ori": (imm, a | (imm & M32)), "andi": (imm, a & (imm & M32)),
                "slli": (shamt, a << shamt), "srli": (shamt, (a & M32) >> shamt),
                "srai": (shamt, s32(a) >> shamt)}
        for op, (im, res) in iops.items():
            lines.append(f"    {op} a5, a3, {im}\n")
            check("a5", res)
    # LUI
    lines.append("    lui  a5, 0xABCDE\n"); check("a5", 0xABCDE000)
    # x0 is hard-wired
    lines.append("    addi x0, x0, 5\n    add  a5, x0, x0\n"); check("a5", 0)
    # stores/loads with sign extension at every byte offset (scratch @0x9000)
    li("a3", 0x9000)
    li("a4", 0x80FF7F01)
    lines.append("    sw   a4, 0(a3)\n    lw   a5, 0(a3)\n"); check("a5", 0x80FF7F01)
    for off, byte in enumerate([0x01, 0x7F, 0xFF, 0x80]):
        lines.append(f"    lb   a5, {off}(a3)\n"); check("a5", s32(byte << 24) >> 24)
    lines.append("    lh   a5, 0(a3)\n"); check("a5", 0x7F01)
    lines.append("    lh   a5, 2(a3)\n"); check("a5", s32(0x80FF << 16) >> 16)
    li("a4", 0xAA)
    lines.append("    sb   a4, 1(a3)\n    lw   a5, 0(a3)\n"); check("a5", 0x80FFAA01)
    li("a4", 0x1234)
    lines.append("    sh   a4, 2(a3)\n    lw   a5, 0(a3)\n"); check("a5", 0x1234AA01)
    lines.append("    lw   a5, -4(a3)\n"); check("a5", 0)        # negative offset
    # branches: taken and not taken, signed compares
    for a, b in [(5, 5), (5, 6), (-1, 1), (1, -1), (0x80000000, 0x7FFFFFFF)]:
        li("a3", a); li("a4", b)
        for br, taken in [("beq", a == b), ("bne", a != b),
                          ("blt", s32(a) < s32(b)), ("bge", s32(a) >= s32(b))]:
            n[0] += 1
            lbl = f"br{n[0]}"
            lines.append(f"    li   a5, 0\n    {br}  a3, a4, {lbl}\n    li   a5, 1\n{lbl}:\n")
            check("a5", 0 if taken else 1)
    # backward-branch loop: sum 1..10
    lines.append("    li a3, 0\n    li a4, 10\nloop_bk:\n    add a3, a3, a4\n    addi a4, a4, -1\n    bne a4, x0, loop_bk\n")
    check("a3", 55)
    lines.append(f"""    li   t0, 0xA000
    li   a0, 1
    beq  s10, t0, kernel_end
    lw   a0, 0(t0)           # first failing check number
    lui  t1, 0xBAD00
    or   a0, a0, t1
""" + EPILOGUE)
    return {"name": "isa_regression", "asm": "".join(lines), "data": {}, "expect": 1,
            "custom": False, "checks": n[0]}


def illegal(name, word, variants):
    asm = PROLOGUE + f"    li a0, 0x77\n    .word {word:#010x}\n    li a0, 0x99\n" + EPILOGUE
    return {"name": name, "asm": asm, "data": {}, "expect_x10": 0x77, "expect_err": 1,
            "custom": False, "variants": variants, "allow_illegal": True}


# --------------------------------------------------------------------------
# redsum directed tests (REDSUM_EN=1 variants)
# --------------------------------------------------------------------------
TAB = make_table(12345)


def data_for(idx, table=TAB, tab_base=TAB_BASE, idx_base=IDX_BASE):
    d = {idx_base + 4 * i: v for i, v in enumerate(idx)}
    d.update({tab_base + 4 * i: v for i, v in enumerate(table)})
    return d


def rs_basic(name, idx, table=TAB, preset_a0=None, **kw):
    pre = f"    li a0, {preset_a0:#x}\n" if preset_a0 is not None else ""
    asm = PROLOGUE + setup(len(idx)) + pre + f"""kernel_start:
    {CFGTAB('s0')}
    {REDSUM('a0', 'a1', 'a2')}
""" + EPILOGUE
    t = {"name": name, "asm": asm, "data": data_for(idx, table),
         "expect": reference_sum(table, idx), "custom": True}
    t.update(kw)
    return t


def redsum_tests():
    r = random.Random("redsum-tests-1")
    T = []
    T.append(rs_basic("n0_writes_zero", [], preset_a0=0x5A5A))
    T.append(rs_basic("n1", [r.randrange(4096)]))
    T.append(rs_basic("n2", [7, 4095]))
    T.append(rs_basic("repeat_same_idx_100", [1234] * 100))
    # 16-entry conflicts: i, i+16, i+32 ... map to the same set in C16
    T.append(rs_basic("conflict_stride16", [(5 + 16 * (k % 4)) for k in range(64)]))
    T.append(rs_basic("conflict_stride64", [(9 + 64 * (k % 3)) for k in range(96)]))
    T.append(rs_basic("mixed_random_300", [r.randrange(4096) for _ in range(300)]))
    ones = [M32] * 4096
    T.append(rs_basic("overflow_all_ffffffff_1024", [r.randrange(4096) for _ in range(1024)], table=ones))
    T.append(rs_basic("overflow_alt", [0, 1] * 50, table=[0x80000000, 0x80000001] + [0] * 4094))

    # index outside 0..4095 but inside the 20-bit space, and index with bits
    # above 17 set (address wraps mod 2^20 exactly like ordinary loads)
    idx = [0x3000, 0x40000 + 3, 3, 0xFFFC0000 + 3]
    d = data_for(idx)
    d[(TAB_BASE + 4 * 0x3000) & 0xFFFFF] = 0x11111111
    exp = (0x11111111 + 3 * TAB[3]) & M32
    T.append({"name": "index_range_wrap20", "asm": rs_basic("x", [0] * len(idx))["asm"], "data": d,
              "expect": exp, "custom": True})

    # rd = x0: result discarded, a0 preserved
    idx = [r.randrange(4096) for _ in range(10)]
    asm = PROLOGUE + setup(len(idx)) + f"""    li a0, 0x1234
    {CFGTAB('s0')}
    {REDSUM('x0', 'a1', 'a2')}
    add  a0, a0, x0
""" + EPILOGUE
    T.append({"name": "rd_x0", "asm": asm, "data": data_for(idx), "expect": 0x1234, "custom": True})

    # rd overlaps rs1 / rs2 (operands latched at issue)
    for rd in ("a1", "a2"):
        asm = PROLOGUE + setup(len(idx)) + f"""    {CFGTAB('s0')}
    {REDSUM(rd, 'a1', 'a2')}
    add  a0, {rd}, x0
""" + EPILOGUE
        T.append({"name": f"rd_eq_{'rs1' if rd == 'a1' else 'rs2'}", "asm": asm, "data": data_for(idx),
                  "expect": reference_sum(TAB, idx), "custom": True})
    # rs1 == rs2 is legal (count == address); use small address-as-count
    asm = PROLOGUE + f"""    li  s0, {TAB_BASE:#x}
    li  a1, 8
    {CFGTAB('s0')}
    {REDSUM('a0', 'a1', 'a1')}
""" + EPILOGUE
    d = data_for([])
    # words 2..9 of the code region are the indices: compute from image later
    T.append({"name": "rs1_eq_rs2_code_as_indices", "asm": asm, "data": d,
              "expect": "from_image", "expect_fn": ("sum_words", 8, 8, TAB_BASE), "custom": True})

    # two back-to-back redsums, no cfgtab between (cache stays valid)
    idx = [r.choice([3, 19, 35, 700]) for _ in range(40)]
    asm = PROLOGUE + setup(len(idx)) + f"""    {CFGTAB('s0')}
    {REDSUM('a3', 'a1', 'a2')}
    {REDSUM('a4', 'a1', 'a2')}
    xor  a0, a3, a4
    add  a0, a0, a3
""" + EPILOGUE
    s1 = reference_sum(TAB, idx)
    T.append({"name": "back_to_back_no_cfgtab", "asm": asm, "data": data_for(idx),
              "expect": ((s1 ^ s1) + s1) & M32, "custom": True})

    # cfgtab invalidation: same indices, second table at a different base
    tab2 = make_table(999)
    idx = [r.choice([3, 19, 35, 700, 4000]) for _ in range(50)]
    asm = PROLOGUE + setup(len(idx)) + f"""    li   s1, {TAB2_BASE:#x}
    {CFGTAB('s0')}
    {REDSUM('a3', 'a1', 'a2')}
    {CFGTAB('s1')}
    {REDSUM('a4', 'a1', 'a2')}
    xor  a0, a3, a4
    sub  a0, a0, a4
""" + EPILOGUE
    d = data_for(idx)
    d.update({TAB2_BASE + 4 * i: v for i, v in enumerate(tab2)})
    s1, s2 = reference_sum(TAB, idx), reference_sum(tab2, idx)
    T.append({"name": "cfgtab_invalidates_new_base", "asm": asm, "data": d,
              "expect": ((s1 ^ s2) - s2) & M32, "custom": True})

    # table modified by a store, then cfgtab with the SAME base
    k = 700          # set 700%16=12 has no conflicting index in this trace
    assert k in idx and all(i % 64 != k % 64 for i in idx if i != k)
    newv = 0x0BADF00D
    asm = PROLOGUE + setup(len(idx)) + f"""    {CFGTAB('s0')}
    {REDSUM('a3', 'a1', 'a2')}
    li   t1, {newv:#x}
    li   t2, {TAB_BASE + 4 * k:#x}
    sw   t1, 0(t2)
    {CFGTAB('s0')}
    {REDSUM('a4', 'a1', 'a2')}
    xor  a0, a3, a4
    add  a0, a0, a4
""" + EPILOGUE
    tmod = list(TAB); tmod[k] = newv
    s1, s2 = reference_sum(TAB, idx), reference_sum(tmod, idx)
    T.append({"name": "store_then_cfgtab_same_base", "asm": asm, "data": data_for(idx),
              "expect": ((s1 ^ s2) + s2) & M32, "custom": True})

    # error paths: rd must NOT be written, error=1
    idx = [r.randrange(4096) for _ in range(8)]
    base = PROLOGUE + setup(len(idx))
    T.append({"name": "misaligned_index_base", "custom": True, "expect_err": 1, "expect_x10": 0x55,
              "asm": base + f"    li a0, 0x55\n    addi a1, a1, 2\n    {CFGTAB('s0')}\n    {REDSUM('a0','a1','a2')}\n" + EPILOGUE,
              "data": data_for(idx)})
    T.append({"name": "misaligned_table_base", "custom": True, "expect_err": 1, "expect_x10": 0x55,
              "asm": base + f"    li a0, 0x55\n    addi s0, s0, 1\n    {CFGTAB('s0')}\n    {REDSUM('a0','a1','a2')}\n" + EPILOGUE,
              "data": data_for(idx)})
    T.append({"name": "slverr_on_index_read", "custom": True, "expect_err": 1, "expect_x10": 0x55,
              "asm": base + f"    li a0, 0x55\n    {CFGTAB('s0')}\n    {REDSUM('a0','a1','a2')}\n" + EPILOGUE,
              "data": data_for(idx), "plus": {"RERR_ADDR": f"{(IDX_BASE >> 2) + 5:x}"}})
    T.append({"name": "slverr_on_table_read", "custom": True, "expect_err": 1, "expect_x10": 0x55,
              "asm": base + f"    li a0, 0x55\n    {CFGTAB('s0')}\n    {REDSUM('a0','a1','a2')}\n" + EPILOGUE,
              "data": data_for(idx), "plus": {"RERR_ADDR": f"{(TAB_BASE >> 2) + idx[3]:x}"}})
    # reserved-field / funct encodings of custom-0 are illegal
    for nm, word in [("cfgtab_rd_nonzero", 0x0004058B), ("custom0_funct3_2", 0x0000200B),
                     ("custom0_funct7_nonzero", 0x0200100B)]:
        t = illegal("illegal_" + nm, word, None)
        t["custom"] = True
        T.append(t)
    return T


def reset_test(n=256):
    """Reset (CPU + memory) asserted in the middle of a redsum. During reset
    the host sets FLAG=1, so the restarted program skips cfgtab and runs
    redsum with the architectural reset value TABBASE=0. Correct only if
    TABBASE was cleared AND the cache was invalidated by reset."""
    r = random.Random("reset-test-1")
    # Hubs chosen so that, with TABBASE=0 after reset, MEM32[4*hub] lies in
    # the empty gap 0x100-0x1FFC between code and the index list; a distinct
    # nonzero "decoy" value is placed there so the post-reset answer is
    # nonzero and differs from the sum over the real table.
    hubs = r.sample(range(0x100 // 4, 0x2000 // 4), 8)
    idx = [r.choice(hubs) for _ in range(n)]
    asm = PROLOGUE + f"""    lui  t0, {FLAG_ADDR >> 12:#x}
    lw   t1, {FLAG_ADDR & 0xFFF}(t0)
""" + setup(n) + f"""    bne  t1, x0, second
    {CFGTAB('s0')}
second:
    {REDSUM('a0', 'a1', 'a2')}
""" + EPILOGUE
    data = data_for(idx)
    for k, h in enumerate(hubs):
        data[4 * h] = 0x01010101 * (k + 1) + 0x10000000
    return {"name": "reset_mid_redsum", "asm": asm, "data": data, "custom": True,
            "expect": "from_image", "expect_fn": ("sum_indexed", IDX_BASE, n, 0),
            "plus": {"RESET_AT": "300", "RESET_LEN": "4", "RESET_FLAG": f"{FLAG_ADDR >> 2:x}"},
            "reset_in_states": (8, 9, 10, 11)}   # RS_IDX_ADDR..RS_TAB_WAIT


def resolve_expect(t, image):
    """For tests whose answer depends on the assembled code image."""
    kind, a, b, c = t["expect_fn"]
    mem = lambda addr: image.get(addr & 0xFFFFC, 0)
    if kind == "sum_words":      # indices are words at byte addr a.. (count b), table base c
        idx = [mem(a + 4 * i) for i in range(b)]
    elif kind == "sum_indexed":  # indices at a (count b), table base c
        idx = [mem(a + 4 * i) for i in range(b)]
    return sum(mem((c + 4 * i) & 0xFFFFF) for i in idx) & M32

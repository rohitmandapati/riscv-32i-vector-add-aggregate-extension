"""Assemble RV32I programs with GNU binutils and check them against the
instruction subset that Rohit's control_unit actually decodes.

Supported subset (from control_unit.sv decode, commit 1366153):
  R  : ADD SUB SLL XOR SRL SRA OR AND           (SLT/SLTU -> decode error)
  I  : ADDI SLLI XORI SRLI SRAI ORI ANDI        (SLTI/SLTIU -> decode error)
  U  : LUI                                      (AUIPC -> decode error)
  LD : LB LH LW                                 (LBU/LHU -> decode error)
  ST : SB SH SW
  BR : BEQ BNE BLT BGE                          (BLTU/BGEU -> decode error)
  SYS: EBREAK (0x00100073) halts
  NOT supported: JAL, JALR, AUIPC, FENCE, ECALL, CSR*, M/A/C extensions.
Extension (REDSUM_EN=1 only): custom-0 (0001011) cfgtab / redsum.
"""
import os
import shutil
import subprocess
import tempfile

PREFIX = os.environ.get("RISCV_PREFIX", "riscv64-elf-")

CUSTOM0 = 0b0001011


def _tool(name):
    t = PREFIX + name
    if shutil.which(t) is None:
        raise RuntimeError(f"{t} not found (install riscv64-elf-binutils or set RISCV_PREFIX)")
    return t


def assemble(asm_text, workdir=None):
    """Return (words, symbols) for code linked at address 0."""
    own = workdir is None
    d = tempfile.mkdtemp() if own else workdir
    os.makedirs(d, exist_ok=True)
    src, obj, elf, binf = (os.path.join(d, f) for f in ("p.s", "p.o", "p.elf", "p.bin"))
    with open(src, "w") as f:
        f.write("    .option norvc\n    .option norelax\n" + asm_text)
    subprocess.run([_tool("as"), "-march=rv32i", "-mabi=ilp32", "-mno-relax", "-o", obj, src], check=True)
    subprocess.run([_tool("ld"), "-m", "elf32lriscv", "-Ttext=0", "-e", "0", "--no-relax", "-o", elf, obj], check=True)
    subprocess.run([_tool("objcopy"), "-O", "binary", "-j", ".text", elf, binf], check=True)
    raw = open(binf, "rb").read()
    raw += b"\0" * (-len(raw) % 4)
    words = [int.from_bytes(raw[i:i + 4], "little") for i in range(0, len(raw), 4)]
    syms = {}
    out = subprocess.run([_tool("nm"), elf], check=True, capture_output=True, text=True).stdout
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 3:
            syms[parts[2]] = int(parts[0], 16)
    if own:
        shutil.rmtree(d)
    return words, syms


def classify(w):
    """Return mnemonic if `w` is in the supported subset, else None."""
    op = w & 0x7F
    f3 = (w >> 12) & 7
    f7 = w >> 25
    rd = (w >> 7) & 31
    rs2 = (w >> 20) & 31
    if w == 0x00100073:
        return "ebreak"
    if op == 0b0110011:
        names = {(0, 0): "add", (0, 0x20): "sub", (1, 0): "sll", (4, 0): "xor",
                 (5, 0): "srl", (5, 0x20): "sra", (6, 0): "or", (7, 0): "and"}
        return names.get((f3, f7))
    if op == 0b0010011:
        if f3 == 1:
            return "slli" if f7 == 0 else None
        if f3 == 5:
            return {0: "srli", 0x20: "srai"}.get(f7)
        return {0: "addi", 4: "xori", 6: "ori", 7: "andi"}.get(f3)
    if op == 0b0110111:
        return "lui"
    if op == 0b0000011:
        return {0: "lb", 1: "lh", 2: "lw"}.get(f3)
    if op == 0b0100011:
        return {0: "sb", 1: "sh", 2: "sw"}.get(f3)
    if op == 0b1100011:
        return {0: "beq", 1: "bne", 4: "blt", 5: "bge"}.get(f3)
    if op == CUSTOM0 and f7 == 0:
        if f3 == 0 and rd == 0 and rs2 == 0:
            return "cfgtab"
        if f3 == 1:
            return "redsum"
    return None


def check_isa(words, allow_custom=False, allow_illegal_at=()):
    """Raise if any word is outside the supported subset. Words after the
    first EBREAK are still checked (they may be branch targets)."""
    used = {}
    for i, w in enumerate(words):
        m = classify(w)
        if 4 * i in allow_illegal_at:
            continue
        if m is None:
            raise ValueError(f"unsupported instruction 0x{w:08x} at 0x{4*i:x}")
        if m in ("cfgtab", "redsum") and not allow_custom:
            raise ValueError(f"custom instruction {m} at 0x{4*i:x} in a baseline program")
        used[m] = used.get(m, 0) + 1
    return used


def write_hex(path, image):
    """image: dict byte_addr -> 32-bit word. Writes $readmemh file with @addr
    records (word addresses)."""
    with open(path, "w") as f:
        last = None
        for a in sorted(image):
            wa = a >> 2
            if last is None or wa != last + 1:
                f.write(f"@{wa:x}\n")
            f.write(f"{image[a] & 0xFFFFFFFF:08x}\n")
            last = wa

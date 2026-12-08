# Pinned original baseline RTL (configuration A hardware)

These three files are **verbatim, unmodified copies** of Rohit Mandapati's
original CPU, so the source ZIP can rebuild the baseline without git history.

| field | value |
|---|---|
| author | Rohit Mandapati (rohitm06) |
| source repository | github.com/rohitmandapati/riscv-32i-vector-add-aggregate-extension |
| source commit | `13661534c07d7f5024de041573a3130f5471b047` ("Init commit. 2 BRAM ports, might need to modify some code.", 2026-12-05) |
| source path | `riscv-extension.srcs/sources_1/new/{alu.sv,register_file.sv,control_unit.sv}` |
| copied by | rinatrizvanov, on branch `rinat/indexed-reduction` |

Integrity:

* `SHA256SUMS` holds the SHA-256 of each file.
* The git blob ids equal those in the source commit:
  * `alu.sv` 8fb3142b756528b74850ed5497db6cd090587aaa
  * `register_file.sv` 0134bcb7ff025f24e75a110ebccd9c1aa2330b88
  * `control_unit.sv` 5b91a9595abecc831d41a82316add43a202e82b4

`python3 scripts/verify_baseline.py` checks the SHA-256 sums everywhere,
and also checks the blob ids against the source commit when run inside a git
checkout that contains it. `scripts/sim.py` runs the same SHA-256 check
before every build of the `orig` variant.

**Do not edit these files.** They are not part of the Vivado project (their
module names clash with the modified RTL by design). They are used only by
the `orig` simulation variant.

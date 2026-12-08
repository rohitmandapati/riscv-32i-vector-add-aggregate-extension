"""Reproducible synthetic neighbour-list traces and feature tables.

FROZEN DEFINITIONS (do not change after results are recorded; add new
pattern names instead):
  table      : 4096 uint32 values, Random(f"table-{seed}").getrandbits(32)
  hub        : 16 hub IDs = sample(range(4096), 16); each element is a hub
               (uniformly chosen) with probability 0.9, else uniform(0..4095)
  powerlaw   : Zipf(s=1.0) over ranks 1..4096, rank->node via a random
               permutation of 0..4095
  uniform    : uniform(0..4095), with replacement
  nonrepeat  : sample(range(4096), N) (all distinct)
  contiguous : start + i, start = uniform(0..4096-N)
The RNG for indices is Random(f"{pattern}-{n}-{seed}").
Reference answer: Python integer sum of table[idx] reduced modulo 2**32,
computed independently of the RTL and of the assembly programs.
"""
import random

ROWS = 4096
PATTERNS = ["hub", "powerlaw", "uniform", "nonrepeat", "contiguous"]


def make_table(seed, rows=ROWS):
    r = random.Random(f"table-{seed}")
    return [r.getrandbits(32) for _ in range(rows)]


def make_indices(pattern, n, seed, rows=ROWS):
    r = random.Random(f"{pattern}-{n}-{seed}")
    if pattern == "hub":
        hubs = r.sample(range(rows), 16)
        return [r.choice(hubs) if r.random() < 0.9 else r.randrange(rows) for _ in range(n)]
    if pattern == "powerlaw":
        perm = list(range(rows))
        r.shuffle(perm)
        weights = [1.0 / k for k in range(1, rows + 1)]
        return r.choices(perm, weights=weights, k=n)
    if pattern == "uniform":
        return [r.randrange(rows) for _ in range(n)]
    if pattern == "nonrepeat":
        if n > rows:
            raise ValueError("nonrepeat needs n <= rows")
        return r.sample(range(rows), n)
    if pattern == "contiguous":
        start = r.randrange(rows - n + 1)
        return [start + i for i in range(n)]
    raise ValueError(pattern)


def reference_sum(table, indices):
    return sum(table[i] for i in indices) % (1 << 32)


def trace_stats(indices, cache_entries=(16, 32, 64)):
    """Distinct count and ideal direct-mapped hit counts (cold cache, key =
    index) -- an independent prediction to cross-check RTL cache counters."""
    st = {"distinct": len(set(indices))}
    for e in cache_entries:
        lines = {}
        hits = 0
        for i in indices:
            s = i % e
            if lines.get(s) == i:
                hits += 1
            else:
                lines[s] = i
        st[f"pred_hits_{e}"] = hits
    return st

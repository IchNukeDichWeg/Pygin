"""NNUE/shims/engine_ttways.py -- 2-way bucketed TT, screen arm (24 MiB).

v69 exactly (cengine defaults) except TT_WAYS = 2, and TT_BITS = 20 on both
sides of the screen so the table is under pressure. The base arm is
NNUE/shims/engine_ttways_base.py (v69 at the same 24 MiB).

WHAT IT DOES. The table has always been direct-mapped: one 24-byte slot per
index, so two hot positions on one index evict each other while the table
still has room. With 2 ways a key maps to an aligned pair of slots; the
probe checks both, and a miss stores over the weaker one (a dead FI-115
entry, then an entry from an older search, then the shallower one). Same
memory, same entry format, the per-slot replacement rules unchanged.

WHY. Engine survey 4.9: 17 of 22 surveyed engines bucket their table.

TREE. Fixed-depth node counts move both ways per position (16 UHO
positions at depth 13, 8M-entry table: 10,111,055 -> 10,194,339 total,
+0.8%), so a node count cannot price it. It changes search decisions and
NPS (two slots read per probe), so the screen is TIMED:

    python3 match.py NNUE/shims/engine_ttways.py NNUE/shims/engine_ttways_base.py \\
        5000 0 --workers $(($(nproc)/2)) --tc 10+0.1 --seed 69 \\
        --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed at the shipped table size (TT_BITS 23) on the
fixed 50+0.5 budget before it ships: the small table is where 2 ways can
help, not the size that ships.
"""

import cengine


class Engine(cengine.Engine):
    TT_WAYS = 2               # the one variable (v69: 1)
    TT_BITS = 20              # 24 MiB on both arms: a table under pressure

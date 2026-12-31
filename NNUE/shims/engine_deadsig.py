"""NNUE/shims/engine_deadsig.py -- stronger dead-entry proof in the hash, 24 MiB.

v72 exactly (cengine defaults) except TT_DEADSIG = True, and TT_BITS = 20 on
both sides so the table is under pressure at 10+0.1. The base arm is
NNUE/shims/engine_ttways_base.py (the defaults at the same 24 MiB).

UNMEASURED.

WHAT IT DOES. FI-115 calls an old hash entry dead when it has more men than
the root. Men per side, pawns per side and castling rights per side never go
up either, so an entry with more of any of them than the root cannot recur.

WHY. Replayed over 4 rating games at depth 19, the share of the used table
proven dead at moves 20 to 29 goes from 31% to 60%.

AGAINST IT. negamax stores take any old entry already, so the proof only
decides for qsearch stores. DEADTAG_PC_FIX also killed more entries and read
-7.87 +/- 5.3.

TREE. The bench is the base's: it clears the table before every position.

    python3 match.py NNUE/shims/engine_deadsig.py NNUE/shims/engine_ttways_base.py 5000 0 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 72 --sprt --sprt-min-pairs 1500

A screen ACCEPT is checked again at the shipped table size (TT_BITS 23).
"""

import cengine


class Engine(cengine.Engine):
    TT_DEADSIG = True         # the one variable (default: False)
    TT_BITS = 20              # 24 MiB on both arms: a table under pressure

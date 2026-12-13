"""NNUE/shims/engine_corrfull2.py -- correction history, damped update.

v67 exactly (cengine defaults, v15 net), with CORR_FULL = 2. One variable.

WHAT IT DOES. The same three correction tables as engine_corrfull.py (pawn
structure, White's non-pawn pieces, Black's non-pawn pieces, per side to
move), learned with Stockfish's gravity rule: bonus = gap * depth / 8 capped
at 256, entry += bonus - entry * |bonus| / 1024. The correction
(2*pawn + npw + npb) * 25 / 1024 is at most 100 cp by construction.

WHY. Mode 1 (CORR_FULL = True) lost -99.90 +/- 8.2 on the 12.12.2026 box:
its corrections were too big (mean 64 cp, 47% at the 100 cp cap). The
damped update measured mean 28 cp and 0.1% at the cap locally.

    python3 match.py NNUE/shims/engine_corrfull2.py cengine.py 5000 0 \\
        --workers 0 --nodes 1750000 --seed 67 --sprt --sprt-min-pairs 1500

A screen ACCEPT still needs the fixed-budget timed confirm.
"""

import cengine


class Engine(cengine.Engine):
    CORR_FULL = 2             # the one variable (v67: False)

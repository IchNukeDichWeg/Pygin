"""NNUE/shims/engine_qslazybound.py -- lazy stand-pat returns a bound the margin supports.

v70 exactly (cengine defaults), with QS_LAZY_BOUND = True. One variable.

WHAT IT DOES. When the free eval is 200 cp past the window, qsearch skips the net
and stands pat on the free eval. This returns the free eval minus the margin
above beta, and plus the margin below alpha.

WHY. Audit of v70, entry B-07. The margin only says that the net is past
the window. The net contradicts the returned value in 42% of the fail-lows,
and the parent stores it as a TT bound. Fixed-depth nodes -1.0% (bench) and
-1.7% (60 positions at depth 12), Elo unknown.

RESULT. NULL 23.12.2026: +1.32 +/- 3.9 over 10,000 games, LLR +0.10. In null
bundle list 2; the toggle stays off.

Search decisions only, so the screen was fixed-node:

    python3 match.py NNUE/shims/engine_qslazybound.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70 \\
        --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    QS_LAZY_BOUND = True      # the one variable (v70: False)

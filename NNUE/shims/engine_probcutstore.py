"""NNUE/shims/engine_probcutstore.py -- a ProbCut cut leaves a TT entry.

v69 exactly (cengine defaults), with PROBCUT_STORE = True. One variable.

WHAT IT DOES. A ProbCut cut stores its verified LOWER bound (depth - PROBCUT_RED + 1) with the capture
as TT move. v69 returns without a store, so the next visit has no move and no
eval.

WHY. Engine survey 4.17: JustBot PR 169, +4.32 at 8+0.08.

Search decisions only, so the screen is fixed-node:

    python3 match.py NNUE/shims/engine_probcutstore.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 69 \\
        --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.
"""

import cengine


class Engine(cengine.Engine):
    PROBCUT_STORE = True      # the one variable (v69: False)

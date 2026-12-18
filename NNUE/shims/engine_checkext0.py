"""NNUE/shims/engine_checkext0.py -- no check extension.

v69 exactly (cengine defaults), with CHECK_EXT_BUDGET = 0. One variable.

WHAT IT DOES. A move that gives check no longer extends the search by one
ply (P-47's per-line budget, 5 since v36, set to 0). Singular extensions
(v68) still extend a check when it is the only good move.

WHY. Survey second pass: JustBot +9.96 and Cinder +5.60 for removing it.
Pygin's own data points the same way: raising the budget to 8 lost
-4.59 +/- 6.8 over 10,000 games vs v36. That was before singular
extensions, so this is a different experiment, not a re-try of P-47.

Search decisions only, so the screen is fixed-node:

    python3 match.py NNUE/shims/engine_checkext0.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 69 \\
        --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.
"""

import cengine


class Engine(cengine.Engine):
    CHECK_EXT_BUDGET = 0      # the one variable (v69: 5)

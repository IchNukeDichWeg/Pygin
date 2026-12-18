"""NNUE/shims/engine_futbest.py -- futility raises the fail-soft best.

v69 exactly (cengine defaults), with FUT_BEST = True. One variable.

WHAT IT DOES. When frontier futility prunes quiet moves at a depth-1 node,
the node's fail-soft best rises to the futility value (static eval +
margin, still below alpha) instead of staying at the best searched score.
The pruned moves were judged to reach at most that value, so the upper
bound the node returns no longer understates them.

WHY. Survey second pass: JustBot +7.85 and +2.18. Stockfish does the same.

Search decisions only, so the screen is fixed-node:

    python3 match.py NNUE/shims/engine_futbest.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 69 \\
        --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.
"""

import cengine


class Engine(cengine.Engine):
    FUT_BEST = True           # the one variable (v69: False)

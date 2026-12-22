"""NNUE/shims/engine_killerclear.py -- killers of the grandchildren cleared on entry.

v70 exactly (cengine defaults), with KILLER_CLEAR = True. One variable.

WHAT IT DOES. Every negamax node clears the killers of ply+2 (its grandchildren, same side
to move) on entry. Killers are indexed by ply, so without this a node
inherits the killers a different subtree left at that ply.

WHY. Engine survey, small items: Stockfish did this for years.

Search decisions only, so the screen is fixed-node:

    python3 match.py NNUE/shims/engine_killerclear.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70 \\
        --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.
"""

import cengine


class Engine(cengine.Engine):
    KILLER_CLEAR = True       # the one variable (v70: False)

"""NNUE/shims/engine_killerclear.py -- killers of the grandchildren cleared on entry.

SINCE v71 THIS SHIM EQUALS cengine.py: KILLER_CLEAR is the shipped default.
Kept so the old commands still resolve; it measures nothing new now.

v70 exactly (cengine defaults of that time), with KILLER_CLEAR = True. One variable.

WHAT IT DOES. Every negamax node clears the killers of ply+2 (its grandchildren, same side
to move) on entry. Killers are indexed by ply, so without this a node
inherits the killers a different subtree left at that ply.

WHY. Engine survey, small items: Stockfish did this for years.

RESULT. 22.12.2026: +3.93 +/- 4.0 over 10,000 games, LLR +1.56. No bound was
crossed, but the cap rule (docs/null_bundle.md) promotes it to the 50+0.5
confirm. It is not accepted yet.

Search decisions only, so the screen was fixed-node:

    python3 match.py NNUE/shims/engine_killerclear.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70 \\
        --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    KILLER_CLEAR = True       # the one variable (v70: False)

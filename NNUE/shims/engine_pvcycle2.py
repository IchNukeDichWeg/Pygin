"""NNUE/shims/engine_pvcycle2.py -- CYCLE_PV screen arm.

cengine defaults, with CYCLE_PV = 2. One variable.

WHAT. Level 1 (NNUE/shims/engine_pvcycle.py) and one more case: a depth-0
node whose alpha the upcoming-repetition bound (CYCLE_DETECT) has raised never
returns less than that draw.

WHY. Audit finding LEAD-01 (24.12.2026). Such a node goes to qsearch, which
tries captures and promotions only. It cannot find the quiet move that repeats
and returns its stand-pat or its best capture, so the parent reads the move as far better than the draw the
opponent can force. Reproduced on 8/6k1/8/8/8/8/8/R5K1 after Ra2 Kg8: root
move Ra1 at depth 1 with alpha -60 returns +591 where -50 is right. One
iteration deeper the node finds the repetition by itself, so the wrong value
lives at the leaf of the PV. It needs no 1 cp match.

The effect on strength is expected to be small: the run is a check for a loss,
not a hunt for a gain. The depth-11 bench does not move with it on (683,814
nodes; its positions have no game history).

Search decisions only, so the run is fixed-node, on a fixed budget of 10,000
games without --sprt (the default bounds test for a gain):

    python3 match.py NNUE/shims/engine_pvcycle2.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70
"""

import cengine


class Engine(cengine.Engine):
    CYCLE_PV = 2         # the one variable (default: 0)

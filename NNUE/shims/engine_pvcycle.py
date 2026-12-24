"""NNUE/shims/engine_pvcycle.py -- CYCLE_PV screen arm.

cengine defaults, with CYCLE_PV = 1. One variable.

WHAT. An open-window node at depth >= 1 keeps its PV status when the
upcoming-repetition bound (CYCLE_DETECT) raises alpha to beta - 1.

WHY. Audit finding L2b2-01 (24.12.2026). Without it such a node is searched as
a zero-window node: the TT cutoffs, late move pruning and frontier futility
apply, the one quiet move that forces the draw can be dropped, and the node
returns less than the draw it has just proved. Reproduced on
8/6k1/8/8/8/8/8/R5K1 after Ra2 Kg8: root move Ra1 at depth 2 returns +626 with
alpha -51 and -50 with alpha -52.

It needs the parent's alpha exactly 1 cp from the draw score, so the effect on
strength is expected to be near zero: the run is a check for a loss, not a
hunt for a gain. The depth-11 bench does not move with it on (683,814 nodes).

Search decisions only, so the run is fixed-node, on a fixed budget of 10,000
games without --sprt (the default bounds test for a gain):

    python3 match.py NNUE/shims/engine_pvcycle.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70
"""

import cengine


class Engine(cengine.Engine):
    CYCLE_PV = 1         # the one variable (default: 0)

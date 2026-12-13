"""NNUE/shims/engine_improving.py -- the improving flag, net era.

v67 exactly (cengine defaults, v15 net), with IMPROVING = True. One variable.

WHAT IT DOES. A node is improving when the side to move's static eval beat
its own eval two plies up. Improving nodes prune one ply deeper in RFP; not
improving widens the frontier futility margin by RFP_MARGIN/2 and adds one
ply of LMR on quiets. PV nodes compute a static eval.

WHY. Engine survey 4.10: every surveyed engine ties its margins to it. The
one measurement (+0.38 +/- 6.8, 10k at 45+0.1 vs v34) was on the
hand-crafted eval, before the net, ProbCut and the current pruning.

    python3 match.py NNUE/shims/engine_improving.py cengine.py 5000 0 \\
        --workers 0 --nodes 1750000 --seed 67 --sprt --sprt-min-pairs 1500

A screen ACCEPT still needs the fixed-budget timed confirm.
"""

import cengine


class Engine(cengine.Engine):
    IMPROVING = True          # the one variable (v67: False)

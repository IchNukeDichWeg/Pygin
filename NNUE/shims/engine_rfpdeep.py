"""NNUE/shims/engine_rfpdeep.py -- reverse futility pruning cuts deeper

v72 exactly (cengine defaults) except RFP_DEEP_STEP = 20 and RFP_DEPTH = 8.

UNMEASURED in games.

WHAT IT DOES. Reverse futility pruning drops a node whose static eval is far
above beta. v72 asks for 60 cp per ply of depth, up to depth 6. This arm asks
for 60 cp per ply for the first 2 plies and 20 cp for each further ply, up to
depth 8: 200 cp instead of 360 at depth 6 (not improving).

WHY. On v72's own games a cut was wrong about as often at depth 8 as at depth
3 when the eval was equally far above beta. At depth 6 v72 is so careful that
0.2 to 0.4% of the cuts are wrong, at depth 1 it accepts 3 to 7%. The numbers are at
RFP_DEEP_STEP in cengine.py.

Both settings are one idea, the margin at depth, so they are one arm.
RFP_DEPTH is compiled into the fast search copy, so this arm runs on the slow
copy. The opponent is engine_slowbase.py, which does the same.

    python3 match.py NNUE/shims/engine_rfpdeep.py NNUE/shims/engine_slowbase.py 5000 35000 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 72 --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    RFP_DEEP_STEP = 20        # default: 0, one slope
    RFP_DEPTH = 8             # default: 6
    FAST_SEARCH = False       # default: True; off on both sides

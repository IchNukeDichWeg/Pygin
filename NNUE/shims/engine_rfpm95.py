"""NNUE/shims/engine_rfpm95.py -- RFP_MARGIN 95 screen arm.

Written for v70. Since v71 the base is different (RFP_MARGIN is 62 there, and the net
and the tree changed), so every number below is about v70.

v70 exactly (cengine defaults), with RFP_MARGIN = 95. One variable.

WHAT. Reverse futility pruning cuts a non-PV node when its static eval beats
beta by RFP_MARGIN cp per ply of depth. v70 asks for 80, this arm for 95, so it
prunes less. The value moves one more thing: half of it widens the depth-1
futility margin of a node that is not improving (40 cp in v70, 47 here).

WHY. Engine survey 4.10 item 2 (docs/engine_survey.md): engines use about 50 to
90 cp per ply. Pygin's 80 was never swept with the net. 65 is the other
point of this sweep.

Tree size over the bench positions: 683,814 -> 605,054 nodes at depth 11 and
3,207,814 -> 2,345,922 at depth 13.

Search decisions only, so the screen is fixed-node:

    python3 match.py NNUE/shims/engine_rfpm95.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70 \\
        --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.
"""

import cengine


class Engine(cengine.Engine):
    RFP_MARGIN = 95       # the one variable (v70: 80)

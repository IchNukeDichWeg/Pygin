"""NNUE/shims/engine_rfp8.py -- RFP_DEPTH 8 screen arm.

Written for v70. Since v71 the base is different (RFP_MARGIN is 62 there, and the net
and the tree changed), so every number below is about v70.

v70 exactly (cengine defaults), with RFP_DEPTH = 8. One variable.

WHAT. Reverse futility pruning cuts a non-PV node when its static eval beats
beta by 80 cp per ply of depth (one ply less when the node is improving). v70
does that up to depth 6, this arm up to depth 8.

WHY. Engine survey 4.10 item 2 (docs/engine_survey.md): most surveyed engines
prune this way to depth 7 or deeper, and the median is 8. The limit of 6 was
never measured with the net.

Tree size over the bench positions: 683,814 -> 741,756 nodes at depth 11 and
3,207,814 -> 2,793,306 at depth 13.

Search decisions only, so the screen is fixed-node:

    python3 match.py NNUE/shims/engine_rfp8.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70 \\
        --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.
"""

import cengine


class Engine(cengine.Engine):
    RFP_DEPTH = 8         # the one variable (v70: 6)

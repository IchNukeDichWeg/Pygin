"""NNUE/shims/engine_researchadj.py -- the scout's score sets the re-search depth.

v69 exactly (cengine defaults), with RESEARCH_ADJ = True. One variable.

WHAT IT DOES. A reduced scout that beats alpha is re-searched one ply deeper when it
beat the best score so far by more than 50 cp, and one ply shallower when by
less than 8 cp. If the shallower depth is the scout's own, the zero-window
re-search is skipped. v69 always re-searches at the full depth.

WHY. Engine survey 4.17: JustBot PR 194, +7.29 at 8+0.08 and +3.67 at 40+0.4.

Search decisions only, so the screen is fixed-node:

    python3 match.py NNUE/shims/engine_researchadj.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 69 \\
        --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.
"""

import cengine


class Engine(cengine.Engine):
    RESEARCH_ADJ = True      # the one variable (v69: False)

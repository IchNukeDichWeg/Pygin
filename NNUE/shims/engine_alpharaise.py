"""NNUE/shims/engine_alpharaise.py -- search shallower after an alpha raise.

v70 exactly (cengine defaults), with ALPHA_RAISE = True. One variable.

WHAT IT DOES. Each time a move raises alpha at a PV node (depth 3 to 11, no
mate score), the moves after it are searched one ply shallower. The root is
not reduced.

WHY. Audit of v70, entry I-02. A second raise in the same node is rare, so the
later moves need less depth to be refuted. Three other engines carry this
rule. Bench nodes at depth 11: 613,051 (v70: 683,814, -10.3%); at depth 13:
2,264,304 (v70: 3,207,814, -29.4%). Elo unknown.

Search decisions only, so the screen is fixed-node:

    python3 match.py NNUE/shims/engine_alpharaise.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70 \\
        --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget, which also
checks the doubt that the gain shrinks at longer clocks.
"""

import cengine


class Engine(cengine.Engine):
    ALPHA_RAISE = True      # the one variable (v70: False)

"""NNUE/shims/engine_lmpcheck.py -- LMP_CHECK screen arm.

v70 exactly (cengine defaults), with LMP_CHECK = True. One variable.

WHAT. At depth 1 to 3, late move pruning drops every quiet move after the
first 6, 10 or 14. With the toggle on, a quiet move that checks the king
directly is searched anyway. Discovered checks are still dropped.

WHY. Engine survey port 3 (docs/engine_survey_ports.md): JustBot PR 60, +2.18
+/- 1.74 at 8+0.08. Pygin's futility pruning and its reductions already spare
checks; late move pruning is the one place that does not.

Search decisions only, so the screen is fixed-node:

    python3 match.py NNUE/shims/engine_lmpcheck.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70 \\
        --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.

RESULT. REJECTED 23.12.2026: ACCEPT H0 after 7,997 games, stopped early at LLR
-2.953 with -5.69 +/- 4.6.
"""

import cengine


class Engine(cengine.Engine):
    LMP_CHECK = True      # the one variable (v70: False)

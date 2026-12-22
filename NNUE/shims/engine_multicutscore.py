"""NNUE/shims/engine_multicutscore.py -- multicut reads the exclusion search's score.

v70 exactly (cengine defaults), with MULTICUT_SCORE = True. One variable.

WHAT IT DOES. When the singular exclusion search scores at least beta without the TT
move, the node cuts and returns the midpoint of that score and beta. v69 cuts
only when the singular bound itself reaches beta, and returns the bound.

WHY. Engine survey 4.17: Hobbes PR 454, +5.36 STC and +4.62 LTC.

RESULT. REJECTED 23.12.2026: ACCEPT H0 after 5,879 games, -8.22 +/- 5.3
(stopped early), LLR -2.96. The toggle stays off.

Search decisions only, so the screen was fixed-node:

    python3 match.py NNUE/shims/engine_multicutscore.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70 \\
        --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    MULTICUT_SCORE = True      # the one variable (v70: False)

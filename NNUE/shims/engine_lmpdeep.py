"""NNUE/shims/engine_lmpdeep.py -- LMP_DEEP screen arm.

SINCE v71 THIS SHIM EQUALS cengine.py: LMP_DEEP is the shipped default (and LMP_FORMULA replaces its limits).
Kept so the old commands still resolve; it measures nothing new now.

v70 exactly (cengine defaults of that time), with LMP_DEEP = True. One variable.

WHAT. Late move pruning at depth 4 to 8 too: after 3 + depth^2 quiet moves
the rest are dropped, or after half of that (at least 14) when the node is not
improving. The limits at depth 1 to 3 stay as they are.

WHY. Engine survey 4.10 item 3 (docs/engine_survey.md): Stash gained +2.99 and
+4.10 from a formula up to depth 10, and Sirius measures late move pruning at
~23 Elo in its ablation. Pygin stops at depth 3.

Tree size over the bench positions: 683,814 -> 889,899 nodes at depth 11 and
3,207,814 -> 2,811,377 at depth 13.

Search decisions only, so the screen is fixed-node:

    python3 match.py NNUE/shims/engine_lmpdeep.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70 \\
        --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.

RESULT. ACCEPT H1 24.12.2026: 6,436 games, stopped early at LLR +2.953 with
+9.18 +/- 4.9, a size that is biased upward. CONFIRMED 24.12.2026 at 50+0.5
on top of TT_CUT_BONUS, KILLER_CLEAR and the pawn-pair net and against them:
+5.49 +/- 3.8 over a fixed 10,000 games. The match was cut at 8,038 games when the
rented box was reclaimed and finished on a second box with the same code.
"""

import cengine


class Engine(cengine.Engine):
    LMP_DEEP = True      # the one variable (v70: False)

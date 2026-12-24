"""NNUE/shims/engine_hindsight2.py -- hindsight depth adjustment, centred.

v70 exactly (cengine defaults), with HINDSIGHT = 2. One variable.

WHAT. When the move into a node was searched with a reduced scout (R plies),
the node adds its static eval to its parent's. R >= 3 and a sum <= 0 gets one
ply back; R >= 2 and a sum >= 200 cp takes one more ply off. Mode 2 subtracts
161 cp from the sum first.

WHY. Mode 1 read NULL against v67 (+1.29 +/- 4.3, box run 1), but both evals
favour their own side to move, so its sum is about 161 after a neutral move
and not 0. That made the ply back rare and the extra ply off common. The
offset was found while EVAL_SWING_HIST lost (box run 5). This is a different
rule than the one that was screened, so it gets its own screen.

Tree size over the bench positions: 683,814 -> 1,020,098 nodes at depth 11 and
3,207,814 -> 2,452,751 at depth 13.

Search decisions only, so the screen is fixed-node:

    python3 match.py NNUE/shims/engine_hindsight2.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70 \\
        --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.

RESULT. ACCEPT H1 23.12.2026: 7,419 games, stopped early at LLR +2.961 with
+8.24 +/- 4.7, a size that is biased upward. NOT CONFIRMED
24.12.2026: -1.60 +/- 3.8 over a fixed 10,000 games at 50+0.5, played on top of
TT_CUT_BONUS, KILLER_CLEAR and the pawn-pair net and against them.
"""

import cengine


class Engine(cengine.Engine):
    HINDSIGHT = 2         # the one variable (v70: False)

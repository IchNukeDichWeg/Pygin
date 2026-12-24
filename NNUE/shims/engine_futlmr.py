"""NNUE/shims/engine_futlmr.py -- FUT_LMR screen arm.

v70 exactly (cengine defaults), with FUT_LMR = True. One variable.

WHAT. Futility pruning past depth 1. A quiet move whose depth after the
late-move reduction is at most 8 is skipped when the static eval plus 100 plus
120 per remaining ply does not reach alpha. The skip raises the fail-soft best
to that value, as Stockfish does.

WHY. Engine survey 4.10 item 4 (docs/engine_survey.md): 19 of the 22 engines
in the matrix prune this way past depth 1, Pygin stops there. Sirius measured
futility at only ~1 Elo in its ablation, so the gain is not a given.

Tree size over the bench positions: 683,814 -> 590,862 nodes at depth 11 and
3,207,814 -> 3,225,494 at depth 13.

Search decisions only, so the screen is fixed-node:

    python3 match.py NNUE/shims/engine_futlmr.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70 \\
        --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.

RESULT. ACCEPT H1 23.12.2026: 8,034 games, stopped early at LLR +2.953 with
+7.66 +/- 4.4, a size that is biased upward. NOT CONFIRMED
24.12.2026: -0.63 +/- 3.8 over a fixed 10,000 games at 50+0.5, played on top of
TT_CUT_BONUS, KILLER_CLEAR and the pawn-pair net and against them. Against v70,
without those three, it read +0.72 +/- 4.2 over 8,242 games at 50+0.5 (cut by the
loss of the box). So the base arm is not what hides the screen gain.
"""

import cengine


class Engine(cengine.Engine):
    FUT_LMR = True      # the one variable (v70: False)

"""NNUE/shims/engine_evalswinghist.py -- quiet history from the static-eval swing.

v70 exactly (cengine defaults), with EVAL_SWING_HIST = True. One variable.

WHAT IT DOES. The quiet move that led to a node gains or loses butterfly history by how
far it moved the static eval, clamped to [-3, 9] (a depth-6 cutoff is worth
36). Depth below 7 only.

WHY. docs/engine_survey_ports.md section 2: JustBot PR 196, +8.44 at 40+0.4;
Hobbes +1.63. PRIOR_CM, on the same table entry, lost 5.42 here, so the prior
is mixed.

RESULT. REJECTED 23.12.2026: ACCEPT H0 after 3,021 games, -49.67 +/- 7.3
(stopped early), LLR -7.55. The port misses an offset: the two evals it adds
both favour the side to move, so nearly every move got the largest penalty.
The comment in csearch.c has the numbers. The toggle stays off.

Search decisions only, so the screen was fixed-node:

    python3 match.py NNUE/shims/engine_evalswinghist.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70 \\
        --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    EVAL_SWING_HIST = True      # the one variable (v70: False)

"""NNUE/shims/engine_malusshrink.py -- a quiet malus that shrinks with move index.

v70 exactly (cengine defaults), with MALUS_SHRINK = True. One variable.

WHAT IT DOES. At a quiet cutoff, the quiets tried before the cutter get a malus of
bonus * 8 / (8 + q) by their place q in the order instead of a flat one:
full for the first, half at the 9th, a quarter at the 25th. Main history
and the continuation rows alike; the cutter's bonus is unchanged.

WHY. Engine survey, small items: the early quiets were the ordering's confident guesses, so
their failure carries more information than a late move's.

RESULT. REJECTED 22.12.2026: ACCEPT H0 after 3,636 games, -13.10 +/- 6.6
(stopped early), LLR -2.97. The toggle stays off.

Search decisions only, so the screen was fixed-node:

    python3 match.py NNUE/shims/engine_malusshrink.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70 \\
        --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    MALUS_SHRINK = True       # the one variable (v70: False)

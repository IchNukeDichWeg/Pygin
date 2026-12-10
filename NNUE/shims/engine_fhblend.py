"""NNUE/shims/engine_fhblend.py -- negamax fail-highs pulled toward beta.

v67 exactly (cengine defaults, v15 net), with FH_BLEND = True. One variable.

WHAT IT DOES. A negamax node that fails high returns
(best * depth + beta) / (depth + 1) instead of best, before its TT store.
The margin past beta is the noisy part of a cutoff, and shallow nodes trust
it least. Mate scores and mate-range windows are left alone; the value stays
>= beta, so the bound and the TT flag do not change.

WHY. Engine survey item 4.15 (docs/engine_survey.md): Integral's form,
+7.57 STC / +2.04 LTC there.

At depth 10 over startpos, a QGD middlegame and Kiwipete the node total
moves 253,130 -> 262,566 (selftest 5i4).

    python3 match.py NNUE/shims/engine_fhblend.py cengine.py 5000 0 \\
        --workers 0 --nodes 1750000 --seed 67 --sprt --sprt-min-pairs 1500

NODES instrument (--nodes 1.75M, NPS-calibrated, all cores): a pure
search-decision change. A screen ACCEPT still needs the fixed-budget timed
confirm before it ships.
"""

import cengine


class Engine(cengine.Engine):
    FH_BLEND = True           # the one variable (v67: False)

"""NNUE/shims/engine_rfpblend.py -- RFP returns the eval/beta midpoint.

v67 exactly (cengine defaults, v15 net), with RFP_BLEND = True. One variable.

WHAT IT DOES. When reverse futility prunes (static eval at least the margin
above beta), negamax returns (eval + beta) / 2 instead of the eval. The
fail-soft value reaches the parent's bound and the TT; how far past beta a
static eval sits is its least reliable part.

WHY. Engine survey item 4.15 (docs/engine_survey.md): Simbelmyne and
Obsidian return the midpoint; Integral's related fail-high blend gained
+7.57 STC / +2.04 LTC.

At depth 10 over startpos, a QGD middlegame and Kiwipete the node total
moves 253,130 -> 302,221 (selftest 5i4).

    python3 match.py NNUE/shims/engine_rfpblend.py cengine.py 5000 0 \\
        --workers 0 --nodes 1750000 --seed 67 --sprt --sprt-min-pairs 1500

NODES instrument (--nodes 1.75M, NPS-calibrated, all cores): a pure
search-decision change. A screen ACCEPT still needs the fixed-budget timed
confirm before it ships.
"""

import cengine


class Engine(cengine.Engine):
    RFP_BLEND = True          # the one variable (v67: False)

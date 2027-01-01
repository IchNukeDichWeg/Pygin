"""NNUE/shims/engine_off_ttevalearly.py -- TT_EVAL_EARLY off

v72.1 exactly (cengine defaults) except the settings below.

UNMEASURED on v72.1.

A feature that is ON, switched off. It was measured on an older engine, and
nobody has checked since that it still gains. A clear loss ends the test early
and keeps the feature.

TT_EVAL_EARLY read +14.68 +/- 6.6 on v69 (stopped at its bound, so the size
reads high) and was confirmed in a bundle. It saves calls of the net, 19.6% of
them when it was built. The net costs less time now (speed work in v72.1),
and the early entry takes a slot in the hash table.

Changes a value of the FIXED list in csearch.c, so this arm runs on the slow
search copy and its opponent is engine_slowbase.py, which does the same.

    python3 match.py NNUE/shims/engine_off_ttevalearly.py NNUE/shims/engine_slowbase.py 5000 75000 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 72 --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    TT_EVAL_EARLY = False     # default: True
    FAST_SEARCH = False       # default: True; off on both sides

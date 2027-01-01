"""NNUE/shims/engine_off_lazynnue.py -- LAZY_NNUE off

v72.1 exactly (cengine defaults) except the settings below.

UNMEASURED on v72.1.

A feature that is ON, switched off. It was measured on an older engine, and
nobody has checked since that it still gains. A clear loss ends the test early
and keeps the feature.

LAZY_NNUE read +13.84 +/- 6.4 on v58. It saves calls of the net. The net costs
less time now (speed work in v72.1). The price of the feature is that a cheap
material score stands in for the net.

Changes a value of the FIXED list in csearch.c, so this arm runs on the slow
search copy and its opponent is engine_slowbase.py, which does the same.

    python3 match.py NNUE/shims/engine_off_lazynnue.py NNUE/shims/engine_slowbase.py 5000 95000 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 72 --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    LAZY_NNUE = False         # default: True
    FAST_SEARCH = False       # default: True; off on both sides

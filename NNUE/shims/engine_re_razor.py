"""NNUE/shims/engine_re_razor.py -- RAZOR_MARGIN 400: hopeless nodes go to qsearch

v72.1 exactly (cengine defaults) except the settings below.

UNMEASURED on v72.1.

WHAT IT DOES. At depth 1 to 3, a node whose eval is more than 400 + 250 *
depth cp below alpha asks qsearch, and returns its value if it agrees.

WHY NOW. It never played a game. It was dropped on 29.07.2026 because the tree
grew 3.77% faster per ply (EBF) at this margin. The same gate spoke against
ProbCut, which then gained. Since v69 qsearch scores with the net, so the
check before the cut should be more reliable (inferred).

Changes a value of the FIXED list in csearch.c, so this arm runs on the slow
search copy and its opponent is engine_slowbase.py, which does the same.

    python3 match.py NNUE/shims/engine_re_razor.py NNUE/shims/engine_slowbase.py 5000 50000 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 72 --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    RAZOR_MARGIN = 400        # default: 0
    FAST_SEARCH = False       # default: True; off on both sides

"""NNUE/shims/engine_off_ttcutbonus.py -- TT_CUT_BONUS off

v72.1 exactly (cengine defaults) except the settings below.

UNMEASURED on v72.1.

A feature that is ON, switched off. It was measured on an older engine, and
nobody has checked since that it still gains. A clear loss ends the test early
and keeps the feature.

TT_CUT_BONUS read +5.56 +/- 3.7 on v69 and was confirmed only in a bundle.
Since v72 its bonus is the larger HIST_BONUS, which was not tested alone.

Changes a value of the FIXED list in csearch.c, so this arm runs on the slow
search copy and its opponent is engine_slowbase.py, which does the same.

    python3 match.py NNUE/shims/engine_off_ttcutbonus.py NNUE/shims/engine_slowbase.py 5000 70000 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 72 --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    TT_CUT_BONUS = False      # default: True
    FAST_SEARCH = False       # default: True; off on both sides

"""NNUE/shims/engine_off_probcut.py -- ProbCut off

v72.1 exactly (cengine defaults) except the settings below.

UNMEASURED on v72.1.

A feature that is ON, switched off. It was measured on an older engine, and
nobody has checked since that it still gains. A clear loss ends the test early
and keeps the feature.

ProbCut read +11.44 +/- 6.9 on v55, before the net (the run stopped at its
bound, so the size reads high). Its margin was tuned since.

Changes a value of the FIXED list in csearch.c, so this arm runs on the slow
search copy and its opponent is engine_slowbase.py, which does the same.

    python3 match.py NNUE/shims/engine_off_probcut.py NNUE/shims/engine_slowbase.py 5000 90000 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 72 --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    PROBCUT_MARGIN = 0        # default: 182
    FAST_SEARCH = False       # default: True; off on both sides

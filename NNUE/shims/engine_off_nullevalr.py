"""NNUE/shims/engine_off_nullevalr.py -- NULL_EVALR off

v72.1 exactly (cengine defaults) except the settings below.

UNMEASURED on v72.1.

A feature that is ON, switched off. It was measured on an older engine, and
nobody has checked since that it still gains. A clear loss ends the test early
and keeps the feature.

NULL_EVALR was tested only together with NULL_NODOUBLE, +6.63 +/- 4.5 on v51,
before the net. NULL_NODOUBLE alone moves the bench by 20 nodes of 250,810, so
most of that result probably belongs to this switch. NULL_BASE and NULL_DIV
were tuned with it on, so a loss here says less than a gain.

Changes a value of the FIXED list in csearch.c, so this arm runs on the slow
search copy and its opponent is engine_slowbase.py, which does the same.

    python3 match.py NNUE/shims/engine_off_nullevalr.py NNUE/shims/engine_slowbase.py 5000 80000 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 72 --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    NULL_EVALR = False        # default: True
    FAST_SEARCH = False       # default: True; off on both sides

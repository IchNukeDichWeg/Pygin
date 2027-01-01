"""NNUE/shims/engine_off_qslazy.py -- QS_LAZY_NNUE off

v72.1 exactly (cengine defaults) except the settings below.

UNMEASURED on v72.1.

A feature that is ON, switched off. It was measured on an older engine, and
nobody has checked since that it still gains. A clear loss ends the test early
and keeps the feature.

QS_LAZY_NNUE read +7.47 +/- 4.5 on v69. It saves calls of the net in qsearch.
The net costs less time now (speed work in v72.1).

    python3 match.py NNUE/shims/engine_off_qslazy.py cengine.py 5000 135000 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 72 --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    QS_LAZY_NNUE = False      # default: True

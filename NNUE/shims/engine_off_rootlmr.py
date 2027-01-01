"""NNUE/shims/engine_off_rootlmr.py -- ROOT_LMR off

v72.1 exactly (cengine defaults) except the settings below.

UNMEASURED on v72.1.

A feature that is ON, switched off. It was measured on an older engine, and
nobody has checked since that it still gains. A clear loss ends the test early
and keeps the feature.

ROOT_LMR read +11.12 +/- 5.3 on v50, before the net.

    python3 match.py NNUE/shims/engine_off_rootlmr.py cengine.py 5000 85000 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 72 --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    ROOT_LMR = False          # default: True

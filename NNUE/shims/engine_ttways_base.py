"""NNUE/shims/engine_ttways_base.py -- base arm of the TT_WAYS screen.

v69 exactly (cengine defaults, direct-mapped TT) at TT_BITS = 20 (24 MiB),
the same small table as NNUE/shims/engine_ttways.py, so the table size is
not a second variable in that screen.
"""

import cengine


class Engine(cengine.Engine):
    TT_BITS = 20              # 24 MiB, matches engine_ttways.py

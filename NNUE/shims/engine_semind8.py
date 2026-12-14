"""NNUE/shims/engine_semind8.py -- SINGULAR_EXT with SINGEXT_MIN_DEPTH = 8.

SINGULAR_EXT on (the engine_singext.py arm) plus SINGEXT_MIN_DEPTH = 8. Screened
against engine_singext.py, so the one variable is SINGEXT_MIN_DEPTH.

WHAT IT DOES. The singular test runs from depth 8 instead of 7: fewer verification searches, fewer extensions.

WHY. The other side of the depth sweep around the screened value 7.

    python3 match.py NNUE/shims/engine_semind8.py NNUE/shims/engine_singext.py \\
        5000 0 --workers 0 --nodes 1750000 --seed 67 --sprt --sprt-min-pairs 1500

NODES instrument. A sweep point of box run 2 (14.12.2026); only worth
reading if engine_singext.py itself is confirmed.
"""

import cengine


class Engine(cengine.Engine):
    SINGULAR_EXT = True       # the base arm (engine_singext.py)
    SINGEXT_MIN_DEPTH = 8  # the one variable

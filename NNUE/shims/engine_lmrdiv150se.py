"""NNUE/shims/engine_lmrdiv150se.py -- SINGULAR_EXT with LMR_DIV = 150.

SINGULAR_EXT on (the engine_singext.py arm) plus LMR_DIV = 150. Screened
against engine_singext.py, so the one variable is LMR_DIV.

WHAT IT DOES. Late-move reductions divide by 150 instead of 170 (smaller = reduce more), on top of SINGULAR_EXT.

WHY. LMR_DIV 170 was confirmed in v64 without singular extensions. Extensions change which lines get depth, so the best reduction may have moved.

    python3 match.py NNUE/shims/engine_lmrdiv150se.py NNUE/shims/engine_singext.py \\
        5000 0 --workers 0 --nodes 1750000 --seed 67 --sprt --sprt-min-pairs 1500

NODES instrument. A sweep point of box run 2 (14.12.2026); only worth
reading if engine_singext.py itself is confirmed.
"""

import cengine


class Engine(cengine.Engine):
    SINGULAR_EXT = True       # the base arm (engine_singext.py)
    LMR_DIV = 150          # the one variable

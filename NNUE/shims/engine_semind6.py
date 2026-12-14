"""NNUE/shims/engine_semind6.py -- SINGULAR_EXT with SINGEXT_MIN_DEPTH = 6.

SINGULAR_EXT on (the engine_singext.py arm) plus SINGEXT_MIN_DEPTH = 6. Screened
against engine_singext.py, so the one variable is SINGEXT_MIN_DEPTH.

WHAT IT DOES. The singular test runs from depth 6 instead of 7, so it reaches more nodes.

WHY. Stockfish tests from depth 6 (5 on a TT-PV node). The screened package used 7 without a sweep.

    python3 match.py NNUE/shims/engine_semind6.py NNUE/shims/engine_singext.py \\
        5000 0 --workers 0 --nodes 1750000 --seed 67 --sprt --sprt-min-pairs 1500

NODES instrument. A sweep point of box run 2 (14.12.2026); only worth
reading if engine_singext.py itself is confirmed.
"""

import cengine


class Engine(cengine.Engine):
    SINGULAR_EXT = True       # the base arm (engine_singext.py)
    SINGEXT_MIN_DEPTH = 6  # the one variable

"""NNUE/shims/engine_semargin3.py -- SINGULAR_EXT with SINGEXT_MARGIN = 3.

SINGULAR_EXT on (the engine_singext.py arm) plus SINGEXT_MARGIN = 3. Screened
against engine_singext.py, so the one variable is SINGEXT_MARGIN.

WHAT IT DOES. Singular beta drops 3 cp per ply of depth instead of 2, so fewer TT moves count as singular and multicut fires more often.

WHY. The other side of the margin sweep around the screened value 2.

    python3 match.py NNUE/shims/engine_semargin3.py NNUE/shims/engine_singext.py \\
        5000 0 --workers 0 --nodes 1750000 --seed 67 --sprt --sprt-min-pairs 1500

NODES instrument. A sweep point of box run 2 (14.12.2026); only worth
reading if engine_singext.py itself is confirmed.
"""

import cengine


class Engine(cengine.Engine):
    SINGULAR_EXT = True       # the base arm (engine_singext.py)
    SINGEXT_MARGIN = 3     # the one variable

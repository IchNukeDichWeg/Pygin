"""NNUE/shims/engine_semargin1.py -- SINGULAR_EXT with SINGEXT_MARGIN = 1.

SINGULAR_EXT on (the engine_singext.py arm) plus SINGEXT_MARGIN = 1. Screened
against engine_singext.py, so the one variable is SINGEXT_MARGIN.

WHAT IT DOES. Singular beta drops 1 cp per ply of depth instead of 2 (sbeta = tt - depth), so more TT moves count as singular and fewer nodes end in multicut.

WHY. The package took its constants from the survey without a sweep. Stockfish's drop is about 1 to 2 cp per ply depending on the node type.

    python3 match.py NNUE/shims/engine_semargin1.py NNUE/shims/engine_singext.py \\
        5000 0 --workers 0 --nodes 1750000 --seed 67 --sprt --sprt-min-pairs 1500

NODES instrument. A sweep point of box run 2 (14.12.2026); only worth
reading if engine_singext.py itself is confirmed.
"""

import cengine


class Engine(cengine.Engine):
    SINGULAR_EXT = True       # the base arm (engine_singext.py)
    SINGEXT_MARGIN = 1     # the one variable

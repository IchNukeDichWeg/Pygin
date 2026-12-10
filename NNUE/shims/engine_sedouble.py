"""NNUE/shims/engine_sedouble.py -- double and triple singular extension.

SINGULAR_EXT on (the engine_singext.py arm) plus SE_DOUBLE = True. Screened
against engine_singext.py, so the one variable is SE_DOUBLE.

WHAT IT DOES. A singular TT move whose alternatives fail 16+ cp below the
singular beta gets +2 ply instead of +1; a quiet TT move whose alternatives
fail 100+ cp below gets +3. Non-PV nodes only. The singular package's ply
bounds keep the stacked extensions finite.

WHY. Engine survey item 4.6: Weiss +11.52 STC / +11.18 LTC for the double
extension, Simbelmyne +11.86.

    python3 match.py NNUE/shims/engine_sedouble.py NNUE/shims/engine_singext.py \\
        5000 0 --workers 0 --nodes 1750000 --seed 67 --sprt --sprt-min-pairs 1500

NODES instrument. Only worth reading if engine_singext.py itself passes.
"""

import cengine


class Engine(cengine.Engine):
    SINGULAR_EXT = True       # the base arm (engine_singext.py)
    SE_DOUBLE = True          # the one variable

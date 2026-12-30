"""NNUE/shims/engine_corrfull3.py -- correction history, third form.

SINCE v72 THIS SHIM EQUALS cengine.py: CORR_FULL 3 is the shipped default.
Kept so the old commands still resolve; it measures nothing new now.

v71 exactly (cengine defaults of that time), with one variable changed.

Three tables (pawn structure, White's pieces, Black's pieces) remember by how
much the search result differed from the static eval, and correct the eval of
similar positions.

WHY AGAIN. Modes 1 and 2 lost -99.90 +/- 8.2 and -66.63 +/- 8.1 against v67.
Both differed from every other engine read in three places, and mode 3 removes
them: the raw eval is corrected first and the TT value then replaces it, the
tables learn against the corrected eval, and a capture blocks the update only
when it raised alpha. The net also stands at the qsearch leaves since v69,
which it did not in those two screens. See docs/engine_survey_corr.md, V1.

    python3 match.py NNUE/shims/engine_corrfull3.py cengine.py 5000 0 --nodes 1750000 --workers 0 --seed 71 --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.
"""

import cengine


class Engine(cengine.Engine):
    CORR_FULL = 3             # the one variable (default: False)

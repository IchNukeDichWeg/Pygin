"""NNUE/shims/engine_combined68.py -- every run-2 confirm that holds, together.

The candidate v68 search: the toggles of box run 2 that pass their own
50+0.5 confirm, armed together and measured once against v67 at the shipping
instrument. Its members are set when the confirms are in (box run 2,
NNUE/campaigns/box_run_2026-12-14.md); a member whose confirm fails is
removed here BEFORE the job starts.

    python3 match.py NNUE/shims/engine_combined68.py cengine.py \\
        5000 5000 --workers HALF --tc 50+0.5 --seed 67

TIMED 50+0.5 instrument, fixed 10,000 games, no SPRT.
"""

import cengine


class Engine(cengine.Engine):
    SINGULAR_EXT = True       # singext-confirm: +39.32 +/- 4.0, CONFIRMED
    SE_DOUBLE = True          # sedouble-confirm (vs SINGULAR_EXT)
    # FH_BLEND dropped: its confirm read +1.53 +/- 4.1 (NULL)
    CONT_HIST = True          # lmrchist-confirm (LMR_CHIST reads these rows)
    LMR_CHIST = True          # lmrchist-confirm

"""NNUE/shims/engine_bundle3.py -- NULL bundle, the rest of list 2, as ONE arm.

v70 exactly (cengine defaults), with the seven search entries that are left on
list 2 of docs/null_bundle.md armed together:

    PROBCUT_STORE    off -> on   (+3.40 +/- 4.0 vs v70, LLR +1.238)
    RESEARCH_ADJ     off -> on   (+3.09 +/- 4.1 vs v69, LLR +1.058)
    CONT_HIST_46     off -> on   (+2.75 +/- 4.0 vs v69, LLR +0.872)
    THREAT_HIST_QS   off -> on   (+1.60 +/- 4.1 vs v70, LLR +0.221)
    QS_LAZY_BOUND    off -> on   (+1.32 +/- 3.9 vs v70, LLR +0.100)
    ALPHA_RAISE      off -> on   (+0.90 +/- 4.0 vs v70, LLR -0.155)
    FUT_IMPROVING    0 -> 1      (+0.49 +/- 4.0 vs v70, LLR -0.424)

Each was a positive NULL at 1.75M nodes over the full 10,000 games. None can be
resolved alone, so the house rule measures them together in one run.

NNUE_FINNY is the eighth entry and stays out: it changes speed only, and a
fixed-node match cannot see speed.

Caveat: two entries were measured against v69, before THREAT_HIST changed the
move ordering that CONT_HIST_46 adds to. RESEARCH_ADJ and ALPHA_RAISE both
change the depth of later searches, so they may overlap rather than add.

Search decisions only, so the screen is fixed-node. The offset is 5000, because
the entries were picked on openings 0 to 4999:

    python3 match.py NNUE/shims/engine_bundle3.py cengine.py 5000 5000 \\
        --nodes 1750000 --workers 0 --seed 70 \\
        --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.

RESULT. NULL 23.12.2026. The screen ended at +4.90 +/- 4.0 over 10,000 games,
LLR +2.126, and its one extension at +3.56 +/- 6.3 over 4,000 more. Pooled:
+4.52 +/- 3.4 over 14,000 games, LLR +2.666, short of the +2.944 accept bound.
"""

import cengine


class Engine(cengine.Engine):
    PROBCUT_STORE = True      # v70: False
    RESEARCH_ADJ = True       # v70: False
    CONT_HIST_46 = True       # v70: False
    THREAT_HIST_QS = True     # v70: False
    QS_LAZY_BOUND = True      # v70: False
    ALPHA_RAISE = True        # v70: False
    FUT_IMPROVING = 1         # v70: 0

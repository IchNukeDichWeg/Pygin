"""NNUE/shims/engine_re_bundle.py -- five positive NULLs as one arm, on a clock

v72.1 exactly (cengine defaults) except the settings below.

UNMEASURED on v72.1.

WHAT IT DOES. Five entries of docs/null_bundle.md at the same time. Their
first tests, each about 10,000 games at 1.75M nodes:

    PROBCUT_STORE    +3.40 +/- 4.0 vs v70
    RESEARCH_ADJ     +3.09 +/- 4.1 vs v69
    CONT_HIST_46     +2.75 +/- 4.0 vs v69
    THREAT_HIST_QS   +1.60 +/- 4.1 vs v70
    QS_LAZY_BOUND    +1.32 +/- 3.9 vs v70

WHY AGAIN. engine_bundle3.py held these and two more, read +4.52 +/- 3.4 over
14,000 games, just short of its bound, and never ran on a clock. FUT_IMPROVING
is left out because FUT_DECLINE (v72) replaced it, ALPHA_RAISE because it
changes the depth of later moves, as RESEARCH_ADJ does.
The +4.52 is not an estimate for these five.

Changes a value of the FIXED list in csearch.c, so this arm runs on the slow
search copy and its opponent is engine_slowbase.py, which does the same.

    python3 match.py NNUE/shims/engine_re_bundle.py NNUE/shims/engine_slowbase.py 5000 60000 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 72 --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    PROBCUT_STORE = True      # default: False
    RESEARCH_ADJ = True       # default: False
    CONT_HIST_46 = True       # default: False
    THREAT_HIST_QS = True     # default: False
    QS_LAZY_BOUND = True      # default: False
    FAST_SEARCH = False       # default: True; off on both sides

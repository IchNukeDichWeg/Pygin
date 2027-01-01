"""NNUE/shims/engine_re_capthist.py -- second test of CAPT_HIST, with a larger bonus

v72.1 exactly (cengine defaults) except the settings below.

UNMEASURED on v72.1.

WHAT IT DOES. Captures are ordered by victim plus a learned score. Mode 2
updates that score with the HIST_BONUS size, min(223 * depth, 1546), not with
depth^2.

WHY AGAIN. The first test read -1.53 +/- 4.3 over 10,000 games on v67. One
cutoff at depth 10 added 100 to the table, which is 6 points in the order
against 1024 for one victim class, and the table is wiped every move. So it
could hardly do more than sort captures of the same victim.

Changes a value of the FIXED list in csearch.c, so this arm runs on the slow
search copy and its opponent is engine_slowbase.py, which does the same.

    python3 match.py NNUE/shims/engine_re_capthist.py NNUE/shims/engine_slowbase.py 5000 55000 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 72 --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    CAPT_HIST = 2             # default: False
    FAST_SEARCH = False       # default: True; off on both sides

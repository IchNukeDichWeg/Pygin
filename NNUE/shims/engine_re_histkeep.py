"""NNUE/shims/engine_re_histkeep.py -- second test of HIST_KEEP_ALL: histories stay between moves

v72.1 exactly (cengine defaults) except the settings below.

UNMEASURED on v72.1.

WHAT IT DOES. Every move-ordering table survives from one game move to the
next. The default wipes them at each move. Killers are still wiped.

WHY AGAIN. The first test read -2.64 +/- 4.3 over 10,000 games on v67 with
CONT_HIST on in both engines. The
bonus was depth^2 then, so small that old entries hardly faded. HIST_BONUS (on
since v72) is larger, and its decay makes room for new information.
LMR_CHIST reads these tables and its divisor was tuned on wiped ones, so a
small gain would be a reason to try a larger divisor.

    python3 match.py NNUE/shims/engine_re_histkeep.py cengine.py 5000 40000 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 72 --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    HIST_KEEP_ALL = True      # default: False

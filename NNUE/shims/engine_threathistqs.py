"""NNUE/shims/engine_threathistqs.py -- threat-indexed history for qsearch evasions.

v70 exactly (cengine defaults), with THREAT_HIST_QS = True. One variable.

WHAT IT DOES. In check, qsearch searches quiet evasions too and orders them by the
main history. This reads the entry of the threat plane each move belongs to,
as the main search does.

WHY. Audit of v70, entry B-10. THREAT_HIST splits the history by whether
the from and to squares are attacked; qsearch always reads the plane for two
safe squares, which is wrong for every quiet evasion (111,279 of 111,279 in a
census). Bench +7.6% nodes, 60 positions at depth 12 -1.7%, Elo unknown.

Search decisions only, so the screen is fixed-node:

    python3 match.py NNUE/shims/engine_threathistqs.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70 \\
        --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.
"""

import cengine


class Engine(cengine.Engine):
    THREAT_HIST_QS = True      # the one variable (v70: False)

"""NNUE/shims/engine_nodetm.py -- node-fraction time management.

v67 exactly (cengine defaults, v15 net), with NODE_TM = True. One variable.

WHAT IT DOES. After each completed iteration from depth 7 on, the soft stop
fraction (after the stability rule) is multiplied by (1.5 - f) * 1.08 and
capped at 0.90, where f is the share of this game move's root nodes that
went to the current best move. A clear best move stops sooner, a contested
one runs longer; the hard limit is unchanged. SCALE 1.08 centres the average factor on ~1.0 (mean f
measured ~0.57 over 30 UHO positions at depths 7-12), so the screen measures
where the time goes, not how much of it is used.

WHY. Engine survey item 4.3 (docs/engine_survey.md): 20 of 22 strong engines
do this. Weiss +11.37 STC / +11.76 LTC, Svart +8.15 / +14.31, Simbelmyne
+9.24, Halogen +7.88.

    python3 match.py NNUE/shims/engine_nodetm.py cengine.py 5000 0 \\
        --workers $(($(nproc)/2)) --tc 10+0.1 --seed 67 \\
        --sprt --sprt-min-pairs 1500

TIMED instrument (10+0.1 at cores/2, the recent screens' pattern): time
management cannot be judged at fixed nodes. A screen ACCEPT still needs the
fixed-budget timed confirm before it ships.
"""

import cengine


class Engine(cengine.Engine):
    NODE_TM = True            # the one variable (v67: False)

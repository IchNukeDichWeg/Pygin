"""NNUE/shims/engine_threathist.py -- threat-indexed main history.

SINCE v70 THIS SHIM EQUALS cengine.py: THREAT_HIST is the shipped default
(all four run-4 changes together +43.38 +/- 4.0 vs v69 over a fixed 10,000
games at 50+0.5, 21.12.2026). Kept so the run-4 commands still resolve; it
measures nothing new now.

v69 exactly (cengine defaults), with THREAT_HIST = True. One variable.

WHAT IT DOES. The main (butterfly) history gets four planes, chosen per
move by whether its from square and its to square are attacked by the side
not to move at the node: moving out of a threat and stepping into one are
scored apart. One attack union per negamax node. Same lifecycle as the old
table, which goes unused while armed.

WHY. Engine survey 4.13: Ethereal, Berserk and Stockfish index history by
threats.

It changes move order and costs one attack union per node. Order is the
main effect, so the screen is fixed-node; a screen ACCEPT is confirmed
TIMED on the fixed 50+0.5 budget, which also prices the NPS cost:

    python3 match.py NNUE/shims/engine_threathist.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 69 \\
        --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    THREAT_HIST = True        # the one variable (v69: False)

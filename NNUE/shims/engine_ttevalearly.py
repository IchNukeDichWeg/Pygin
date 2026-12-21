"""NNUE/shims/engine_ttevalearly.py -- static eval into the TT on first compute.

SINCE v70 THIS SHIM EQUALS cengine.py: TT_EVAL_EARLY is the shipped default
(all four run-4 changes together +43.38 +/- 4.0 vs v69 over a fixed 10,000
games at 50+0.5, 21.12.2026). Kept so the run-4 commands still resolve; it
measures nothing new now.

v69 exactly (cengine defaults), with TT_EVAL_EARLY = True. One variable.

WHAT IT DOES. A negamax node that missed the TT writes its static eval as an
eval-only entry (no bound, depth -1, no move) as soon as it is computed.
Before, only the node's final store wrote the eval, so every early exit in
between (reverse futility, null move, probcut) left nothing and the next
visit paid for the net again. The entry takes only an empty, older, dead or
depth <= 0 slot, never a searched entry of this search.

WHY. Survey second pass: Hobbes +12.17 +/- 5.46, JustBot +4.66 STC and
+5.30 LTC.

It saves forward passes (NPS) and also changes decisions: a revisit now
prunes on the exact net value where it used to take the lazy (FI-106)
bound. Both matter, so the screen is TIMED:

    python3 match.py NNUE/shims/engine_ttevalearly.py cengine.py 5000 0 \\
        --workers $(($(nproc)/2)) --tc 10+0.1 --seed 69 \\
        --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.
"""

import cengine


class Engine(cengine.Engine):
    TT_EVAL_EARLY = True      # the one variable (v69: False)

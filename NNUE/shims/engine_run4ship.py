"""NNUE/shims/engine_run4ship.py -- every change run 4 CONFIRMED, as ONE arm.

SINCE v70 THIS SHIM EQUALS cengine.py: all four changes are the shipped default
(all four run-4 changes together +43.38 +/- 4.0 vs v69 over a fixed 10,000
games at 50+0.5, 21.12.2026). Kept so the run-4 commands still resolve; it
measures nothing new now.

v69 exactly (cengine defaults), with the four confirmed changes of box run 4
armed together. Each passed a fixed 10,000-game 50+0.5 confirm against v69,
but never together:

    THREAT_HIST         alone:      +22.48 +/- 3.9
    TT_EVAL_EARLY  \\
    QS_LAZY_NNUE    >   as a bundle: +24.60 +/- 4.0
    CHECK_EXT_BUDGET 0 /

Two separate gains need not add up. This run measures what the next
version would ship, on the same fixed budget, before any default changes.

    python3 match.py NNUE/shims/engine_run4ship.py cengine.py 5000 5000 \\
        --workers $(($(nproc)/2)) --tc 50+0.5 --seed 69
"""

import cengine


class Engine(cengine.Engine):
    THREAT_HIST = True        # v69: False
    TT_EVAL_EARLY = True      # v69: False
    QS_LAZY_NNUE = True       # v69: False
    CHECK_EXT_BUDGET = 0      # v69: 5

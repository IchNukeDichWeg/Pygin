"""NNUE/shims/engine_capthist.py -- capture history on the v67 core.

v67 exactly (cengine defaults, v15 net), with CAPT_HIST = True. One variable.

WHAT IT DOES. A table keyed by colour, mover, target square and victim
learns which captures cut. Captures order on victim class plus that score
(victim * 1024 + h / 16, LVA last) instead of pure MVV-LVA; the SEE split
into good and bad captures is unchanged. Every negamax cutoff gives the
cutting capture the depth^2 bonus and every other capture searched at the
node the malus. Read by negamax, qsearch, ProbCut and the root ordering.

WHY. Engine survey item 4.4 (docs/engine_survey.md): 20 of 22 strong engines
have it; Simbelmyne measured +19.86 +/-9.10, Sirius's ablation ~19. Pygin's
FI-05 described it and was never built.

At fixed depth the tree changes: startpos d12 369,754 -> 354,788; a QGD
middlegame d12 395,540 -> 359,004 (best move h2h3 -> f3e5); Kiwipete d10
94,823 -> 109,155.

    python3 match.py NNUE/shims/engine_capthist.py cengine.py 5000 0 \\
        --workers 0 --nodes 1750000 --seed 67 --sprt --sprt-min-pairs 1500

NODES instrument (--nodes 1.75M, NPS-calibrated, all cores): a pure
search-decision change with a 16 KiB table and no measurable NPS cost, so
the house rule screens it at fixed nodes. A screen ACCEPT still needs the
fixed-budget timed confirm before it ships.
"""

import cengine


class Engine(cengine.Engine):
    CAPT_HIST = True          # the one variable (v67: False)

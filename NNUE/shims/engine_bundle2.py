"""NNUE/shims/engine_bundle2.py -- NULL bundle, list 2, as ONE arm.

v69 exactly (cengine defaults), with both list-2 entries of
docs/null_bundle.md armed together:

    SINGEXT_MARGIN     2 -> 1   (+3.65 +/- 4.0, LLR +1.382 at the cap)
    SINGEXT_MIN_DEPTH  7 -> 6   (+3.61 +/- 4.1, LLR +1.310 at the cap)

Each was a positive NULL at 1.75M nodes over the full 10,000 games, measured
against SINGULAR_EXT on the v67 tree. Neither alone can be resolved, so the
house rule measures them together in one run that goes all the way.

Caveat: the two are not independent. Both make singular extensions fire
more often (a lower margin, and one more depth), so their effects may
overlap rather than add. A NULL here closes both.

Search-decision change, so fixed-node, same instrument as the original
screens:

    python3 match.py NNUE/shims/engine_bundle2.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 69 \\
        --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.
"""

import cengine


class Engine(cengine.Engine):
    SINGEXT_MARGIN = 1        # v69: 2
    SINGEXT_MIN_DEPTH = 6     # v69: 7

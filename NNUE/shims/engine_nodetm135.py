"""NNUE/shims/engine_nodetm135.py -- node-fraction TM, the common constants.

v67 with NODE_TM = True and NODE_TM_SCALE = 1.35: the (1.5 - f) * 1.35 form
most engines ship, instead of the 1.08 that centres the mean factor on 1.0
(see engine_nodetm.py). With the mean f ~0.57 measured here, 1.35 gives a
mean factor ~1.26, so this arm also spends more of each allocation. Queue
filler: it runs after engine_nodetm.py and is read next to it (same
instrument), not as a separate idea.

    python3 match.py NNUE/shims/engine_nodetm135.py cengine.py 5000 0 \\
        --workers $(($(nproc)/2)) --tc 10+0.1 --seed 67 \\
        --sprt --sprt-min-pairs 1500

TIMED instrument (10+0.1 at cores/2), same as engine_nodetm.py.
"""

import cengine


class Engine(cengine.Engine):
    NODE_TM = True
    NODE_TM_SCALE = 1.35      # the common form (engine_nodetm.py: 1.08)

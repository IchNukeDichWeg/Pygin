"""NNUE/shims/engine_hce.py -- the live engine with the net switched off.

One variable: USE_NNUE. For the README question "does the net still pay in
Chess960": cengine.py plays this arm once from the 960 start positions and
once from the standard openings. The search constants stay at the values that
were tuned WITH the net, so the result is what the net is worth to the shipped
engine, not the best the hand-crafted eval could do.

    python3 match.py cengine.py NNUE/shims/engine_hce.py 100 0 --chess960 --tc 5+0.05 --workers N
    python3 match.py cengine.py NNUE/shims/engine_hce.py 100 0 --tc 5+0.05 --workers N
"""

import cengine


class Engine(cengine.Engine):
    USE_NNUE = False

"""NNUE/shims/engine_corrstart.py -- a correction history that is filled before the game

v72 exactly (cengine defaults) except CORR_START = True.

UNMEASURED in games.

WHAT IT DOES. The correction history learns during a game how far the static
eval is off for a pawn structure and for each side's pieces. v72 starts every
game with empty tables. This arm starts with the average of the tables at the
end of 4,000 of v72's own games (data/corr_start_v72.i16).

WHY. On 2,000 games from other openings the error of the static eval inside
the search fell by 1.90 +/- 0.04 cp in the first 8 moves and by 0.66 +/- 0.22
cp later. The same move as a 10 to 20 times longer search: 60.30% to 60.62%,
+0.32 +/- 0.30.

The gain sits at the start of a game, so the screen is timed and plays whole
games. match.py starts a new game for both engines every time.

    python3 match.py NNUE/shims/engine_corrstart.py cengine.py 5000 15000 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 72 --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    CORR_START = True         # the one variable (default: False)
